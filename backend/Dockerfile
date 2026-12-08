# One image for the three Python apps. Each keeps its own virtualenv and runs
# unmodified on its usual port; Caddy fronts them on :8080.
# Build context is this directory; deploy.sh stages app sources into .build/.
FROM python:3.12-slim-bookworm

COPY --from=caddy:2 /usr/bin/caddy /usr/bin/caddy
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

# Model downloads (ColBERT, MiniLM, GLiNER) go to the volume, so they are
# fetched once and survive restarts instead of bloating the image.
ENV PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    HF_HOME=/data/hf \
    PLAYWRIGHT_BROWSERS_PATH=/opt/playwright

# CPU-only PyTorch: the default Linux wheels bundle several GB of CUDA libraries.
ARG TORCH_INDEX=https://download.pytorch.org/whl/cpu

# Dependencies are installed from the manifests alone, before the source is
# copied, so a code change does not reinstall them.

# --- serp-score (mirrors its setup.sh)
COPY .build/serp-score/pyproject.toml /tmp/serp-score/pyproject.toml
RUN uv venv --seed /venv/serp-score \
 && uv pip install --python /venv/serp-score torch --index-url $TORCH_INDEX \
 && uv pip install --python /venv/serp-score -r /tmp/serp-score/pyproject.toml \
 && uv pip install --python /venv/serp-score spacy-transformers keybert \
 && /venv/serp-score/bin/python -m spacy download en_core_web_trf \
 && /venv/serp-score/bin/python -m spacy download en_core_web_lg \
 && /venv/serp-score/bin/playwright install --with-deps chromium \
 && rm -rf /root/.cache /var/lib/apt/lists/*

# --- keyword-research
COPY .build/keyword-research/requirements.txt /tmp/keyword-research/requirements.txt
RUN uv venv --seed /venv/keyword-research \
 && uv pip install --python /venv/keyword-research torch --index-url $TORCH_INDEX \
 && uv pip install --python /venv/keyword-research -r /tmp/keyword-research/requirements.txt \
 && /venv/keyword-research/bin/python -m spacy download en_core_web_lg \
 && rm -rf /root/.cache

# --- emd-finder
COPY .build/emd-finder/requirements.txt /tmp/emd-finder/requirements.txt
RUN uv venv /venv/emd-finder \
 && uv pip install --python /venv/emd-finder -r /tmp/emd-finder/requirements.txt \
 && rm -rf /root/.cache

# --- sources
COPY .build/ /app/
RUN uv pip install --python /venv/serp-score --no-deps -e /app/serp-score && rm -rf /root/.cache

COPY Caddyfile /etc/caddy/Caddyfile
COPY start.sh /start.sh

EXPOSE 8080
CMD ["bash", "/start.sh"]
