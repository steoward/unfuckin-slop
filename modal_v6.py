"""Fit Gemma Design V6 heads on Modal, then evaluate a local held-out gallery."""

import io
from pathlib import Path
import modal

app = modal.App("gemma-design-v6")
image = modal.Image.debian_slim(python_version="3.12").pip_install(
    "numpy==2.2.6", "scikit-learn==1.6.1"
)


@app.function(image=image, cpu=2, timeout=420)
def fit(payload: bytes):
    import numpy as np
    from sklearn.linear_model import LogisticRegression
    import io

    data = np.load(io.BytesIO(payload))
    out = {}
    for key in ("p", "m", "c"):
        a = data["clips" if key == "m" else "stills"].astype(float)
        mu = a.mean((0, 1))
        sd = np.maximum(a.std((0, 1)), 1e-6)
        z = np.clip((a - mu) / sd, -5, 5)
        if key == "c":
            x = z.reshape(-1, z.shape[-1])
            y = np.tile(np.arange(z.shape[1]), len(z))
        else:
            delta = (z[:, 0:1] - z[:, 1:]).reshape(-1, z.shape[-1])
            x = np.vstack([delta, -delta])
            y = np.repeat([1, 0], len(delta))
        clf = LogisticRegression(C=0.35, max_iter=1000).fit(x, y)
        out.update(
            {
                key + "mu": mu,
                key + "sd": sd,
                key + "w": clf.coef_.T,
                key + "b": clf.intercept_,
            }
        )
        print(key, len(y), clf.coef_.shape, flush=True)
    q, v = data["q"].astype(float), data["v"].astype(float)
    # Ridge alignment to video targets. Only training means enter the checkpoint.
    out["qmean"] = q.mean(0)
    out["vmean"] = v.mean(0)
    q = q - out["qmean"]
    v = v - out["vmean"]
    out["projection"] = (
        q.T @ np.linalg.solve(q @ q.T + 0.35 * np.eye(len(q)), v - q)
    ).astype("float32")
    print("Gemma visual projection", out["projection"].shape, len(q), flush=True)
    buf = io.BytesIO()
    np.savez(buf, **out)
    return buf.getvalue()


@app.local_entrypoint()
def main():
    import numpy as np, json, hashlib

    path = Path(".slop-cache/v6")
    data = np.load(path / "features.npz")
    train = data["train"]
    q = np.load(path / "x.npy")
    v = np.load(path / "v.npy")
    s = train[data["si"]]
    m = train[data["mi"]]
    buf = io.BytesIO()
    np.savez(
        buf, q=q[train], v=v[train], stills=data["stills"][s], clips=data["clips"][m]
    )
    ckpt = path / "gemma_design_v6.npz"
    if ckpt.exists():
        raise FileExistsError(ckpt)
    blob = fit.remote(buf.getvalue())
    ckpt.write_bytes(blob)
    w = np.load(ckpt)
    report = dict(
        sha256=hashlib.sha256(blob).hexdigest(),
        train=int(train.sum()),
        test=int((~train).sum()),
    )
    for key in ("p", "m", "c"):
        a = data["clips"][~m] if key == "m" else data["stills"][~s]
        z = np.clip((a - w[key + "mu"]) / w[key + "sd"], -5, 5)
        scores = z @ w[key + "w"] + w[key + "b"]
        if key == "c":
            correct = scores.argmax(2) == np.arange(scores.shape[1])
        else:
            correct = scores[:, 0:1, 0] > scores[:, 1:, 0]
        report[key] = dict(
            n=correct.size,
            correct=int(correct.sum()),
            accuracy=float(correct.mean()),
            by_type=correct.mean(0).tolist(),
        )
    x = q[~train]
    target = v[~train]
    for label, scores in [
        ("raw", x @ target.T),
        (
            "v6",
            ((x - w["qmean"]) @ (np.eye(768) + w["projection"]))
            @ (target - w["vmean"]).T,
        ),
    ]:
        ranks = (scores > scores.diagonal()[:, None]).sum(1) + 1
        report[label] = dict(
            top1=int((ranks == 1).sum()),
            top5=int((ranks <= 5).sum()),
            mrr=float(np.mean(1 / ranks)),
        )
    (path / "results.json").write_text(json.dumps(report, indent=2))
    print(report)
