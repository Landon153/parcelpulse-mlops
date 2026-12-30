"""Score a complete dispatch file and monitor input drift before publishing."""

import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from parcelpulse.data import Dispatch, parse_rows
from parcelpulse.model import load, predict


def drift(reference: dict, rows: list[Dispatch]) -> dict:
    """Population stability index on fixed bins, with a half-count for empty bins."""
    result = {}
    for name, baseline in reference.items():
        values = [getattr(row, name) for row in rows]
        bins = np.searchsorted(baseline["edges"], values)
        expected = np.array(baseline["share"])
        counts = np.bincount(bins, minlength=len(expected))
        actual = (counts + 0.5) / (len(rows) + 0.5 * len(expected))
        expected = np.maximum(expected, 1e-6)
        expected /= expected.sum()
        result[name] = float(np.sum((actual - expected) * np.log(actual / expected)))
    return result


def score(release: dict, data: bytes) -> dict:
    rows = parse_rows(data.decode(), Dispatch)
    scores = predict(release["model"], rows)
    psi = drift(release["reference"], rows)
    return {
        "version": release["version"],
        "input_sha256": hashlib.sha256(data).hexdigest(),
        "count": len(rows),
        "psi": psi,
        "drift_alerts": [name for name, value in psi.items() if value >= 0.2],
        "predictions": [
            {"parcel_id": rows[i].parcel_id, "late_probability": round(float(scores[i]), 6)}
            for i in np.argsort(-scores, kind="stable")
        ],
    }


def local_batch(release: Path, source: Path, destination: Path) -> dict:
    if destination.resolve() in {source.resolve(), release.resolve()}:
        raise ValueError("Choose a separate output file")
    report = score(load(release), source.read_bytes())
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as temp:
        staged = Path(temp) / "report.json"
        staged.write_text(json.dumps(report, indent=2), encoding="utf-8")
        staged.replace(destination)
    report.pop("predictions")
    return report


def cloud_batch(release: Path, inbox: str, outbox: str) -> dict:
    from google.api_core.exceptions import PreconditionFailed
    from google.cloud import storage

    client = storage.Client()
    source = client.bucket(inbox).get_blob("dispatch.jsonl")
    if source is None:
        raise FileNotFoundError("Upload dispatch.jsonl to the input bucket before running the job")
    report = score(load(release), source.download_as_bytes(if_generation_match=source.generation))
    report["generation"] = source.generation
    key = f"{report['version']}/{source.generation}.json"
    target = client.bucket(outbox).blob(key)
    try:
        target.upload_from_string(
            json.dumps(report), content_type="application/json", if_generation_match=0
        )
        status = "published"
    except PreconditionFailed:
        status = "already_published"
    report.pop("predictions")
    return {**report, "status": status, "object": key}
