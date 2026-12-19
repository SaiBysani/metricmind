# syntax=docker/dockerfile:1

# ---------- Stage 1: build the React frontend ----------
FROM node:22-alpine AS frontend
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

# ---------- Stage 2: Python backend + static frontend ----------
FROM python:3.12-slim AS runtime

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    FASTEMBED_CACHE_PATH=/app/.fastembed_cache \
    PORT=8000

WORKDIR /app

RUN pip install --upgrade pip

# Install backend dependencies (cached layer as long as pyproject.toml is unchanged)
COPY backend/pyproject.toml /app/backend/pyproject.toml
RUN pip install /app/backend

# Application source, Git-versioned knowledge, evaluation set, recorded demo replays
COPY backend/ /app/backend/
COPY knowledge/ /app/knowledge/
COPY evaluation/ /app/evaluation/
COPY data/replays/ /app/data/replays/
COPY --from=frontend /app/frontend/dist /app/frontend/dist

RUN pip install --no-deps /app/backend

# Pre-download FastEmbed models (MiniLM dense + Qdrant/bm25 sparse) so cold starts
# do not depend on Hugging Face availability.
RUN python -c "from fastembed import TextEmbedding, SparseTextEmbedding; TextEmbedding(model_name='sentence-transformers/all-MiniLM-L6-v2'); SparseTextEmbedding(model_name='Qdrant/bm25')"

EXPOSE 8000

# Railway / Render inject PORT. DuckDB generation and Qdrant indexing happen
# automatically in the FastAPI startup lifespan when missing.
CMD sh -c "uvicorn metricmind.main:app --host 0.0.0.0 --port ${PORT:-8000}"
