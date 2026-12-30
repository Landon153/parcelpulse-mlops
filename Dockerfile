FROM python:3.12-slim AS builder
WORKDIR /srv
RUN pip install --no-cache-dir uv==0.14.0
COPY pyproject.toml uv.lock ./
COPY src/ src/
RUN uv sync --locked --no-dev --extra cloud --no-editable

FROM python:3.12-slim
WORKDIR /srv
ENV PATH="/srv/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1
COPY --from=builder /srv/.venv .venv
COPY runs/release.json release.json
USER 10001:10001
RUN python -c "from parcelpulse.api import create_app; create_app()"
CMD ["uvicorn", "parcelpulse.api:create_app", "--factory", "--host", "0.0.0.0", "--port", "8080"]
