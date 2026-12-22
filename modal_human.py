"""Pairwise Bradley-Terry head on real Calista votes. Only the training partition goes to Modal."""

import modal

app = modal.App("gemma-design-human-preference")
image = modal.Image.debian_slim(python_version="3.12").pip_install(
    "numpy==2.2.6", "scikit-learn==1.6.1"
)


@app.function(image=image, cpu=2, timeout=600)
def train(payload: bytes):
    import io
    import numpy as np
    from sklearn.linear_model import LogisticRegression
    from sklearn.model_selection import KFold

    d = np.load(io.BytesIO(payload))
    f, match = d["features"].astype(float), d["votes"]

    def fit(ids, mix, c):
        mu = f[ids].mean(0)
        sd = np.maximum(f[ids].std(0), 1e-5)
        # Each block has comparable energy regardless of dimension.
        scale = (
            np.r_[np.full(768, mix / (768**0.5)), np.full(31, (1 - mix) / (31**0.5))]
            / sd
        )
        z = (f - mu) * scale
        p = match[np.isin(match[:, :2], ids).all(1)]
        delta = z[p[:, 0]] - z[p[:, 1]]
        clf = LogisticRegression(C=c, fit_intercept=False, max_iter=1000, tol=1e-7)
        clf.fit(
            np.vstack((delta, delta)),
            np.repeat([1, 0], len(p)),
            sample_weight=np.r_[p[:, 2], p[:, 3]],
        )
        return mu, scale * clf.coef_[0]

    trials = []
    for mix in (0, 0.25, 0.5, 0.75, 1):
        for c in (0.03, 0.3, 3, 30):
            loss = 0
            for a, b in KFold(n_splits=5, shuffle=True, random_state=62026).split(f):
                mu, w = fit(a, mix, c)
                pred = (f - mu) @ w
                p = match[np.isin(match[:, :2], b).all(1)]
                margin = pred[p[:, 0]] - pred[p[:, 1]]
                loss += float(
                    p[:, 2] @ np.logaddexp(0, -margin)
                    + p[:, 3] @ np.logaddexp(0, margin)
                )
            trials.append((loss, mix, c))
    loss, mix, c = min(trials)
    print("Calista training only", len(f), int(match[:, 2:].sum()), "CV", loss, mix, c)
    mu, w = fit(np.arange(len(f)), mix, c)
    out = io.BytesIO()
    np.savez(out, mu=mu, w=w, mix=mix, regularization=c)
    return out.getvalue()


@app.local_entrypoint()
def main(directory: str, previous: str = ""):
    import csv, hashlib, io, json
    from pathlib import Path
    import numpy as np
    from human_features import split, REV

    folder = Path(directory)
    features = np.load(folder / "features.npy")
    assert features.shape == (100, 799) and np.isfinite(features).all()
    with (folder / "comparisons.csv").open() as stream:
        rows = list(csv.DictReader(stream))

    def matches(ids):
        lookup = {v: i for i, v in enumerate(ids)}
        return np.array(
            [
                (
                    lookup[int(r["im1"])],
                    lookup[int(r["im2"])],
                    int(r["w1"]),
                    int(r["w2"]),
                )
                for r in rows
                if int(r["im1"]) in lookup and int(r["im2"]) in lookup
            ]
        )

    a, b = split()
    assert set(a).isdisjoint(b)
    p = matches(a)
    buf = io.BytesIO()
    np.savez(buf, features=features[a], votes=p)
    ckpt = folder / "human_preference.npz"
    if ckpt.exists():
        raise FileExistsError(ckpt)
    blob = train.remote(buf.getvalue())
    ckpt.write_bytes(blob)
    w = np.load(ckpt)
    t = matches(b)
    z = features[b]
    if previous:
        v6 = np.load(previous)
        old = np.clip((z[:, 768:] - v6["pmu"]) / v6["psd"], -5, 5) @ v6["pw"]

    def metrics(scores):
        margin = scores.ravel()[t[:, 0]] - scores.ravel()[t[:, 1]]
        winners = np.sign(t[:, 2] - t[:, 3])
        correct = np.where(
            margin > 0, t[:, 2], np.where(margin < 0, t[:, 3], t[:, 2:].sum(1) * 0.5)
        )
        return dict(
            correct=float(correct.sum()),
            votes=int(t[:, 2:].sum()),
            accuracy=float(correct.sum() / t[:, 2:].sum()),
            majority=float((winners == np.sign(margin))[winners != 0].mean()),
        )

    report = dict(
        source=REV,
        sha256=hashlib.sha256(blob).hexdigest(),
        train=a,
        test=b,
        train_votes=int(p[:, 2:].sum()),
        embedding_mix=float(w["mix"]),
        C=float(w["regularization"]),
        old=metrics(old) if previous else None,
        human=metrics((z - w["mu"]) @ w["w"]),
    )
    (folder / "report.json").write_text(json.dumps(report, indent=2))
    print(report)
