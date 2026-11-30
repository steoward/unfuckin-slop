"""Archive original prompt entries and recover their exact bytes."""
import hashlib
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from source_bundle import resolve_file, safe_relative, sha256_file

ENTRY = re.compile(
    rb"^(?:\xef\xbb\xbf)?={50,}\r?\n\[\d+\] (?P<title>[^\r\n]+)\r?\n"
    rb"(?P<header>(?:(?!^-{50,}\r?$)[^\r\n]*\r?\n)+)^-{50,}\r?\n",
    re.MULTILINE,
)
TRAILER = re.compile(rb"\r?\n(?:#{50,}\r?\n# |={50,}\r?\nEND OF COLLECTION)")


def prompt_entries(path, *, with_provenance=False):
    data = path.read_bytes()
    entries = list(ENTRY.finditer(data))
    count = re.search(rb"^Total free [^:\r\n]+:\s*([\d,]+)", data, re.MULTILINE)
    if not entries or (count and len(entries) != int(count[1].replace(b",", b""))):
        raise ValueError(f"Unexpected entry count in {path}: {len(entries)}")
    file_sha256 = hashlib.sha256(data).hexdigest() if with_provenance else None
    for index, match in enumerate(entries):
        end = entries[index + 1].start() if index + 1 < len(entries) else len(data)
        if trailer := TRAILER.search(data, match.end(), end):
            end = trailer.start()
        body = data[match.end():end].decode().replace("\r\n", "\n").replace("\r", "\n").strip()
        title = match["title"].decode()
        header = match["header"].decode().replace("\r\n", "\n")
        origin = None
        if with_provenance:
            contents = data[match.start():end]
            origin = {"file": path.name, "file_sha256": file_sha256, "offset": match.start(),
                      "bytes": len(contents), "sha256": hashlib.sha256(contents).hexdigest()}
        yield title, header, body, origin


def save_prompt_files(source, destination, names):
    """Copy a set of whole dumps together. A differing archive requires a new path."""
    if not destination.exists():
        destination.parent.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix=".prompts-", dir=destination.parent) as temporary:
            stage = Path(temporary) / "prompts"
            stage.mkdir()
            for name in names:
                (stage / name).write_bytes((source / name).read_bytes())
            stage.rename(destination)
    for name in names:
        if sha256_file(source / name) != sha256_file(destination / name):
            raise ValueError(f"Prompt archive differs from the supplied file: {name}")
    return destination


def open_prompt_entry(root, origin):
    name = safe_relative(origin["file"])
    offset, length = origin["offset"], origin["bytes"]
    if len(name.parts) != 1 or type(offset) is not int or type(length) is not int or offset < 0 or length < 1:
        raise ValueError("Invalid original prompt byte range")
    path = resolve_file(root, str(name))
    with path.open("rb") as stream:
        stream.seek(offset)
        contents = stream.read(length)
    if len(contents) != length or hashlib.sha256(contents).hexdigest() != origin["sha256"]:
        raise ValueError(f"Original prompt entry differs from the archived bytes: {name} at {offset}")
    return contents.decode()
