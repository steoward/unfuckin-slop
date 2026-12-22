import modal
from modal_gemma2 import image, volume, ROOT

app = modal.App("gemma-design-vision-extract")


@app.function(
    image=image.add_local_python_source("modal_gemma2"),
    volumes={str(ROOT): volume},
    gpu="L40S",
    timeout=480,
)
def extract(images):
    import semantic_index as s
    import os, io
    import numpy as np
    import torch
    from PIL import Image

    os.environ["UNFSLOP_OFFLINE"] = "1"
    model = s.load_encoder(vision=True, adapter=False).float()
    result = []
    for i in range(0, len(images), 8):
        group = [
            {"image": Image.open(io.BytesIO(raw)).convert("RGB")}
            for raw in images[i : i + 8]
        ]
        result.extend(
            model.encode(group, normalize_embeddings=True, show_progress_bar=False)
        )
    return np.array(result).astype("float32").tobytes()


@app.local_entrypoint()
def main(directory: str):
    import io, numpy as np
    from PIL import Image
    from pathlib import Path
    from v6_critic import spatial

    p = Path(directory)
    batch, desc = [], []
    for i in range(100):
        im = Image.open(p / f"{i}.png").convert("RGB")
        desc.append(spatial(np.array(im.resize((128, 96)))))
        im.thumbnail((512, 512))
        b = io.BytesIO()
        im.save(b, format="PNG")
        batch.append(b.getvalue())
    vec = np.frombuffer(extract.remote(batch), dtype=np.float32).reshape(100, 768)
    assert np.isfinite(vec).all()
    np.save(p / "gpu.npy", np.column_stack([vec, desc]))
