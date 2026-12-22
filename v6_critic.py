"""Gemma Design V6. Shared extraction for video and browser screenshots."""

from pathlib import Path
import numpy as np

LABELS = ("original", "contrast", "detail", "occlusion")


def spatial(frame):
    x = frame.astype(np.float32) / 255
    l = x @ np.array([0.299, 0.587, 0.114], np.float32)
    edges = np.abs(np.diff(l, axis=1))[:-1] + np.abs(np.diff(l, axis=0))[:, :-1]
    tiles = l.reshape(6, 16, 8, 16).std((1, 3))

    def stats(a):
        return [a.mean(), a.std(), *np.quantile(a, [0.1, 0.5, 0.9, 0.99])]

    return np.array(
        stats(l)
        + stats(np.ptp(x, axis=2))
        + stats(edges)
        + stats(tiles)
        + [
            (edges < 0.002).mean(),
            (edges > 0.22).mean(),
            (tiles < 0.005).mean(),
            np.abs(np.diff(l, n=2, axis=1)).mean(),
            np.abs(np.diff(l, n=2, axis=0)).mean(),
            (l < 0.04).mean(),
            (l > 0.96).mean(),
        ],
        dtype=np.float32,
    )


def motion(frames):
    x = frames.astype(np.float32).mean(-1) / 255
    d = np.diff(x, axis=0)
    step = np.abs(d).mean((1, 2))
    speed = step.mean() + 1e-6
    accel = np.abs(np.diff(d, axis=0)).mean((1, 2)) / speed
    y = step / speed
    return np.array(
        [
            y.std(),
            y.max(),
            np.median(y),
            np.min(y),
            np.mean(y < 0.05),
            accel.mean(),
            accel.std(),
            accel.max(),
            np.median(accel),
            np.mean(abs(np.diff(y))),
            np.mean(np.abs(x[2:] - x[:-2])) / speed,
            np.mean(np.abs(x[4:] - x[:-4])) / speed,
            np.mean(np.sign(d[1:]) * np.sign(d[:-1])),
        ],
        np.float32,
    )


def negatives(f, rng):
    from PIL import Image, ImageFilter

    b = f.copy()
    h, w = rng.integers(30, 57), rng.integers(52, 87)
    y, x = rng.integers(1, 96 - h), rng.integers(1, 128 - w)
    b[y : y + h, x : x + w] = rng.integers(15, 240)
    return [
        f,
        (128 + (f.astype(float) - 128) * rng.uniform(0.15, 0.5)).astype("uint8"),
        np.asarray(
            Image.fromarray(f).filter(ImageFilter.GaussianBlur(rng.uniform(1.4, 3)))
        ),
        b,
    ]


def make(path):
    import json

    rng = np.random.default_rng(528)
    records = json.loads((path / "split.json").read_bytes())
    stills, clips, si, mi = [], [], [], []
    for i, r in enumerate(records):
        if not (path / f"{i}.npy").exists():
            continue
        v = np.load(path / f"{i}.npy")
        for f in v[2::6]:
            if f.std() < 8:
                continue
            stills.append([spatial(z) for z in negatives(f, rng)])
            si.append(i)
        if np.abs(np.diff(v.astype(float), axis=0)).mean() < 0.5:
            continue
        bad = v.copy()
        bad[3::4] = v[2 : len(v) - 1 : 4]
        clips.append([motion(z) for z in (v, bad, v[rng.permutation(len(v))])])
        mi.append(i)
    np.savez(
        path / "features.npz",
        stills=stills,
        clips=clips,
        si=si,
        mi=mi,
        train=[r["split"] == "train" for r in records],
    )


def assess(frames, weights):
    def predict(z, prefix):
        x = np.clip((z - weights[prefix + "mu"]) / weights[prefix + "sd"], -5, 5)
        return x @ weights[prefix + "w"] + weights[prefix + "b"]

    s = np.stack([spatial(f) for f in frames])
    logits = predict(s, "c")
    probs = np.exp(logits - logits.max(1, keepdims=True))
    result = dict(
        corruption_margin=float(predict(s, "p").mean()),
        diagnostic=dict(
            zip(LABELS, (probs / probs.sum(1, keepdims=True)).mean(0).tolist())
        ),
    )
    if (
        len(frames) >= 8
        and np.abs(np.diff(np.array(frames, dtype=float), axis=0)).mean() > 0.5
    ):
        result["motion"] = float(predict(motion(np.asarray(frames)), "m").item())
    return result


if __name__ == "__main__":
    import sys, json

    if len(sys.argv) == 1:
        make(Path(".slop-cache/v6"))
    else:
        from PIL import Image

        frames = [
            np.asarray(Image.open(f).convert("RGB").resize((128, 96)))
            for f in sys.argv[2:]
        ]
        print(json.dumps(assess(frames, np.load(sys.argv[1]))))
