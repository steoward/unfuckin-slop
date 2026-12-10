FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.5 /uv /usr/local/bin/uv
ENV UV_PYTHON_DOWNLOADS=never \
    HF_HOME=/cache/huggingface \
    PYTHONUNBUFFERED=1
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project
COPY LICENSE NOTICE.md embeddinggemma.py semantic_index.py visual_annotations.py runtime_setup.py search_design_showcases.py compose_rank.py source_bundle.py ./
ENTRYPOINT ["/app/.venv/bin/python", "/app/embeddinggemma.py"]
CMD ["check"]
