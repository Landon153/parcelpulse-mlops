"""Train, qualify and serialize a dispatch-time classifier without pickled code."""

import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import sklearn
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss
from sklearn.preprocessing import StandardScaler

from parcelpulse.data import Delivery, Dispatch, parse_rows

FEATURES = ("distance_km", "promised_hours", "queue_minutes", "rain_mm")
MIN_LIFT = 0.10


def matrix(rows: list[Dispatch], variant: str) -> np.ndarray:
    values = np.array([[getattr(row, name) for name in FEATURES] for row in rows])
    if variant == "linear":
        return values
    if variant != "weather":
        raise ValueError("Unknown feature recipe")
    distance, _, queue, rain = values.T
    return np.column_stack((values, rain * distance, (queue > 90) & (rain > 10)))


def predict(model: dict, rows: list[Dispatch]) -> np.ndarray:
    x = matrix(rows, model["recipe"])
    logits = ((x - model["mean"]) / model["scale"]) @ model["weights"] + model["bias"]
    return 1 / (1 + np.exp(-np.clip(logits, -50, 50)))


def split(rows: list[Delivery]) -> tuple[list[Delivery], list[Delivery], list[Delivery]]:
    rows = sorted(rows, key=lambda r: r.dispatched_at)
    first = rows[int(len(rows) * 0.6)].dispatched_at
    second = rows[int(len(rows) * 0.8)].dispatched_at
    # A label is eligible only after its delivery scan arrives.
    train = [r for r in rows if r.delivered_at < first]
    validation = [r for r in rows if first <= r.dispatched_at and r.delivered_at < second]
    test = [r for r in rows if r.dispatched_at >= second]
    for part in (train, validation, test):
        if len(part) < 50 or len({r.late for r in part}) < 2:
            raise ValueError(
                "Each time window needs at least 50 completed examples and both classes"
            )
    return train, validation, test


def fit(rows: list[Delivery], recipe: str) -> dict:
    features = matrix(rows, recipe)
    scaler = StandardScaler().fit(features)
    classifier = LogisticRegression(max_iter=500).fit(
        scaler.transform(features), [r.late for r in rows]
    )
    return {
        "recipe": recipe,
        "mean": scaler.mean_.tolist(),
        "scale": scaler.scale_.tolist(),
        "weights": classifier.coef_[0].tolist(),
        "bias": float(classifier.intercept_[0]),
    }


def evaluate(model: dict, rows: list[Delivery]) -> dict:
    actual = np.array([int(r.late) for r in rows])
    scores = predict(model, rows)
    # Rank the highest-risk 10% for manual intervention.
    top = np.argsort(-scores, kind="stable")[: len(rows) // 10]
    return {
        "average_precision": float(average_precision_score(actual, scores)),
        "late_rate": float(actual.mean()),
        "brier": float(brier_score_loss(actual, scores)),
        "precision_at_10pct": float(actual[top].mean()),
    }


def profile(rows: list[Delivery]) -> dict:
    reference = {}
    for name, column in zip(FEATURES, matrix(rows, "linear").T, strict=True):
        edges = np.unique(np.quantile(column, [0.2, 0.4, 0.6, 0.8]))
        counts = np.bincount(np.searchsorted(edges, column), minlength=len(edges) + 1)
        reference[name] = {"edges": edges.tolist(), "share": (counts / len(rows)).tolist()}
    return reference


def train(path: Path, output: Path) -> dict:
    data = path.read_bytes()
    rows = parse_rows(data.decode(), Delivery)
    training, validation, test = split(rows)
    models = [fit(training, name) for name in ("linear", "weather")]
    metrics = {m["recipe"]: evaluate(m, validation) for m in models}
    winner = max(models, key=lambda m: metrics[m["recipe"]]["average_precision"])
    holdout = evaluate(winner, test)
    passed = holdout["average_precision"] - holdout["late_rate"] >= MIN_LIFT
    release = {
        "format": 1,
        "data_sha256": hashlib.sha256(data).hexdigest(),
        "sklearn": sklearn.__version__,
        "features": list(FEATURES),
        "split_sizes": [len(training), len(validation), len(test)],
        "excluded_unresolved": len(rows) - len(training) - len(validation) - len(test),
        "validation": metrics,
        "test": holdout,
        "approved": passed,
        "min_lift": MIN_LIFT,
        "model": winner,
        "reference": profile(training),
    }
    payload = json.dumps(release, sort_keys=True, indent=2, allow_nan=False).encode()
    version = hashlib.sha256(payload).hexdigest()[:16]
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output) as directory:
        temporary = Path(directory) / "release.json"
        temporary.write_bytes(payload)
        temporary.replace(output / f"{version}.json")
    return {"version": version, "winner": winner["recipe"], "approved": passed, "test": holdout}


def load(path: Path) -> dict:
    payload = path.read_bytes()
    release = json.loads(payload)
    if release["format"] != 1 or release["features"] != list(FEATURES):
        raise ValueError("Incompatible release format or features")
    if release["approved"] is not True:
        raise ValueError("Release failed the holdout gate")
    release["version"] = hashlib.sha256(payload).hexdigest()[:16]
    return release
