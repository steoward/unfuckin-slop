import concurrent.futures
import hashlib
import json
import sys
from pathlib import Path

import modal

run = sys.argv[1]
if not run.replace("-", "").replace("_", "").isalnum():
    raise ValueError("Bad run name")
v = modal.Volume.from_name("unfslop-gemma2-training")
root = "runs/" + run + "/"
out = Path("design_showcases/Gemma Design")


def fetch(name, sha=None, remote=None):
    path = (out / name).resolve()
    if not path.is_relative_to(out.resolve()):
        raise ValueError('Path outside the profile')
    if sha and path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == sha:
        return path.read_bytes()
    data = b"".join(v.read_file(remote or (root + name)))
    if sha and hashlib.sha256(data).hexdigest() != sha:
        raise ValueError(name)
    path.parent.mkdir(exist_ok=True, parents=True)
    tmp = path.with_suffix(path.suffix + ".part")
    tmp.write_bytes(data)
    tmp.replace(path)
    print(name, len(data), flush=True)
    return data


info = json.loads(fetch("evaluation.json"))
report = json.loads(fetch("report.json"))
files = [("inference/" + k, v) for k, v in info["adapter_sha256"].items()]
files.extend(("catalog/" + k, v) for k, v in info["files"].items())
files.append(("train.json", report["corpus_sha256"]))
with concurrent.futures.ThreadPoolExecutor(5) as executor:
    list(executor.map(lambda pair: fetch(*pair), files))
for pool in ["components", "showcases"]:
    for row in json.loads((out / "catalog" / (pool + "_meta.json")).read_bytes()):
        for asset in row.get("media", []):
            if ".." in Path(asset["path"]).parts or Path(asset["path"]).anchor:
                raise ValueError("Invalid path")
            fetch(
                "catalog/media/" + asset["path"],
                asset["sha256"],
                "inputs/eg2-full-dec10/media/" + asset["path"],
            )
