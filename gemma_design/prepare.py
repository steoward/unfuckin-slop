"""Recreate the reviewed private training set from pinned design documentation."""

import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from urllib.parse import urljoin, urlparse
from urllib.request import urlopen

cache = Path(".slop-cache")
cache.mkdir(exist_ok=True)
spec = Path(__file__).parent
manifest = json.loads((spec / "doc_hashes.json").read_text("utf8"))
for file, sha in manifest.items():
    local = cache / file
    if not local.is_file():
        url = (
            "https://www.obsidianui.dev/r/registry.json"
            if file == "obsidian-registry.json"
            else "https://" + file.removesuffix(".md") + "/llms.txt"
        )
        with urlopen(url, timeout=30) as response:
            raw = response.read()
        if hashlib.sha256(raw).hexdigest() != sha:
            raise ValueError(f"Updated upstream document requires review: {url}")
        local.write_bytes(raw)
    if hashlib.sha256(local.read_bytes()).hexdigest() != sha:
        raise ValueError(f"Changed documentation: {file}")
sources = json.loads((spec / "sources.json").read_text("utf8"))
refs = json.loads((spec / "resources.json").read_text("utf8"))
records = []


def add(title, desc, url, query, group, source, excerpt=None):
    records.append(
        dict(
            id="gd-" + hashlib.sha256(url.encode()).hexdigest()[:14],
            title=title,
            source_url=url,
            source_site=urlparse(url).hostname,
            category=group,
            description=desc,
            queries=query,
            origin=source,
            excerpt=excerpt,
        )
    )


for k, (title, en, ar) in refs.items():
    if sources[k]["status"] != 200:
        raise ValueError(k)
    d = sources[k]
    value = d["description"].split(" - ")[0][:220].strip()
    if not value or "Next.js" == d["title"]:
        value = d["title"]
    add(
        title,
        en + ". " + value,
        "https://" + k.split("?")[0].rstrip("/"),
        [ar, en, title + " " + ar],
        "Design resource",
        k,
    )
patterns = {
    "ui.shadcn.com": "/docs/components/",
    "reactbits.dev": "/(?:components|backgrounds|animations|text-animations|micro)/",
    "bencho.dev": "/blocks/",
    "animate-ui.com": "/docs/(?:components|primitives)/",
    "cult-ui.com": "/docs/components/",
    "affectui.com": "/components/",
    "magicui.design": "/docs/components/",
    "keylineicons.com": "/categories/",
}
seen = set()
for host, pattern in patterns.items():
    for line in (cache / (host + ".md")).read_text("utf8").splitlines():
        m = re.match(r"\s*- \[([^\]]+)\]\(([^)]+)\)(?: \(.*?\))?: (.*)", line)
        if not m:
            continue
        name, url, desc = m.groups()
        url = urljoin("https://" + host, url)
        p = urlparse(url)
        if (
            not re.match(pattern, p.path)
            or p.hostname not in {host, "www." + host}
            or url in seen
        ):
            continue
        if host == "affectui.com" and "(Free" not in desc:
            continue
        desc = desc.split(" CLI:")[0].split(". ")[0].strip().rstrip(".")[:230]
        if host == "keylineicons.com":
            desc = f"{name} icons for shadcn/ui, stroke, two-tone, duotone or fill, rounded or sharp"
        key = re.sub(r"\W", "", name + desc).lower()
        if len(desc) < 12 or key in seen:
            continue
        seen.update([url, key])
        add(
            name + " · " + host,
            desc,
            url,
            [desc, host + " " + name],
            "Icon family" if host == "keylineicons.com" else "UI component",
            host,
        )
for item in json.loads((cache / "obsidian-registry.json").read_text("utf8"))["items"]:
    slug = item["name"]
    name = slug.replace("-", " ").title()
    files = [
        f for f in item["files"] if f["path"].endswith(".tsx") and f["content"].strip()
    ]
    if not files:
        continue
    f = next((f for f in files if f["path"].endswith("/" + slug + ".tsx")), files[0])
    code = f["content"]
    symbols = list(
        dict.fromkeys(re.findall(r"(?:function|interface|type|const) ([A-Z]\w+)", code))
    )[:10]
    desc = (
        "React "
        + name
        + " · "
        + ", ".join(item.get("dependencies", [])[:6])
        + " · "
        + " ".join(symbols)
    )
    start = re.search(r"(?:export )?(?:function|interface|type|const) [A-Z]", code)
    pos = start.start() if start else 0
    add(
        name + " · ObsidianUI",
        desc,
        "https://www.obsidianui.dev/r/" + slug + ".json",
        ["ObsidianUI " + name + " React source", name + " " + " ".join(symbols)],
        "React component",
        "obsidianui.dev",
        code[pos : pos + 445],
    )

if len(set(r["id"] for r in records)) != len(records):
    raise ValueError("Duplicate URLs")
by_title = {r["title"]: r for r in records}
for line in (spec / "arabic.txt").read_text("utf8").splitlines():
    name, q = line.split("|")
    r = by_title[name + " · reactbits.dev"]
    if int(r["id"][-6:], 16) % 10 == 0:
        raise ValueError("Cannot train on a held-out record")
    r["queries"].append(q)
# Preserve the original Windows training file byte for byte.
raw = (
    json.dumps(records, ensure_ascii=False, indent=1)
    .replace("\n", "\r\n")
    .encode()
)
print(
    len(records),
    Counter(r["category"] for r in records),
    hashlib.sha256(raw).hexdigest(),
)
(cache / "balanced.json").write_bytes(raw)
