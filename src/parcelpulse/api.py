"""Serve a qualified release with optional shadow or sticky canary evaluation."""

import hashlib
import os
from pathlib import Path

from fastapi import FastAPI, Response
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Histogram,
    generate_latest,
)

from parcelpulse.data import Dispatch
from parcelpulse.model import load, predict


def bucket(parcel_id: str) -> int:
    digest = hashlib.sha256(parcel_id.encode()).digest()
    return int.from_bytes(digest[:8], "big") % 100


def create_app() -> FastAPI:
    primary = load(Path(os.getenv("RELEASE", "release.json")))
    candidate_path = os.getenv("CANDIDATE")
    candidate = load(Path(candidate_path)) if candidate_path else None
    percent = int(os.getenv("CANARY_PERCENT", "0"))
    if not 0 <= percent <= 100 or (percent and not candidate):
        raise ValueError(
            "Use a 0–100 canary percentage and provide a candidate for positive traffic"
        )
    if candidate and candidate["version"] == primary["version"]:
        raise ValueError("Choose distinct primary and candidate releases")

    app = FastAPI(title="ParcelPulse", version="1.0")
    registry = CollectorRegistry()
    served = Counter("parcelpulse_served", "Returned predictions", ["arm"], registry=registry)
    latency = Histogram("parcelpulse_seconds", "Prediction time", registry=registry)
    gap = Histogram(
        "parcelpulse_score_gap",
        "Absolute difference between primary and candidate",
        buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1),
        registry=registry,
    )

    @app.get("/healthz")
    def health():
        return {
            "primary": primary["version"],
            "candidate": candidate and candidate["version"],
            "canary_percent": percent,
        }

    @app.get("/metrics")
    def metrics():
        return Response(generate_latest(registry), headers={"Content-Type": CONTENT_TYPE_LATEST})

    @app.post("/v1/predict")
    def classify(row: Dispatch):
        with latency.time():
            arm = "primary"
            chosen = primary
            probability = predict(primary["model"], [row])[0]
            if candidate:
                other = predict(candidate["model"], [row])[0]
                gap.observe(abs(float(probability - other)))
                if bucket(row.parcel_id) < percent:
                    arm, chosen, probability = "candidate", candidate, other
            served.labels(arm).inc()
            return {
                "parcel_id": row.parcel_id,
                "version": chosen["version"],
                "arm": arm,
                "late_probability": round(float(probability), 6),
            }

    return app
