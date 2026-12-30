import json
from datetime import timedelta
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from google.api_core.exceptions import PreconditionFailed
from google.cloud import storage
from pydantic import ValidationError

from parcelpulse.__main__ import run_demo
from parcelpulse.api import bucket, create_app
from parcelpulse.batch import cloud_batch, local_batch
from parcelpulse.data import Delivery, Dispatch, parse_rows
from parcelpulse.model import load, split, train


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    folder = tmp_path_factory.mktemp("runs")
    run_demo(folder, 17)
    return folder


@pytest.fixture
def request_row(demo):
    return json.loads((demo / "dispatch.jsonl").read_text().splitlines()[0])


@pytest.fixture(autouse=True)
def isolate(monkeypatch):
    for key in ("CANDIDATE", "CANARY_PERCENT", "RELEASE"):
        monkeypatch.delenv(key, raising=False)


def test_label_availability(demo):
    history = parse_rows((demo / "history.jsonl").read_text(), Delivery)
    boundary = history[3600].dispatched_at
    history[0].delivered_at = boundary + timedelta(hours=1)
    training, validation, test = split(list(reversed(history)))
    assert history[0] not in training
    assert max(row.delivered_at for row in training) < min(row.dispatched_at for row in validation)
    assert max(row.delivered_at for row in validation) < min(row.dispatched_at for row in test)


def test_release_is_reproducible_and_drift_is_specific(demo):
    release = load(demo / "release.json")
    rerun = train(demo / "history.jsonl", demo / "releases")
    assert release["version"] == rerun["version"]
    assert release["test"]["average_precision"] > release["test"]["late_rate"] + 0.10
    for scenario, alerts in (("dispatch", []), ("storm", ["rain_mm"])):
        report = json.loads((demo / f"{scenario}-report.json").read_text())
        assert report["version"] == release["version"]
        assert report["drift_alerts"] == alerts
        values = [row["late_probability"] for row in report["predictions"]]
        assert values == sorted(values, reverse=True)


def test_rejected_release_is_blocked(demo, tmp_path, monkeypatch):
    monkeypatch.setattr("parcelpulse.model.MIN_LIFT", 1.0)
    rejected = train(demo / "history.jsonl", tmp_path)
    assert not rejected["approved"]
    with pytest.raises(ValueError, match="holdout gate"):
        load(tmp_path / f"{rejected['version']}.json")


@pytest.mark.parametrize(
    "change",
    [
        {"distance_km": -1},
        {"delivered_at": "2026-05-01T12:00:00Z"},
        {"rain_mm": float("nan")},
        {"dispatched_at": "2025-01-01T01:02:03"},
    ],
)
def test_dispatch_rejects_bad_or_future_features(request_row, change):
    with pytest.raises(ValidationError):
        Dispatch.model_validate({**request_row, **change})


def test_invalid_batch_preserves_previous_report(demo, tmp_path, request_row):
    source = tmp_path / "duplicate.jsonl"
    source.write_text((json.dumps(request_row) + "\n") * 2)
    output = tmp_path / "report.json"
    output.write_text("previous")
    with pytest.raises(ValueError, match="Duplicate"):
        local_batch(demo / "release.json", source, output)
    assert output.read_text() == "previous"


def test_api_matches_batch_and_rejects_label(demo, monkeypatch, request_row):
    monkeypatch.setenv("RELEASE", str(demo / "release.json"))
    client = TestClient(create_app())
    response = client.post("/v1/predict", json=request_row)
    assert response.status_code == 200
    batch = json.loads((demo / "dispatch-report.json").read_text())
    matching = next(r for r in batch["predictions"] if r["parcel_id"] == request_row["parcel_id"])
    assert response.json() == {**matching, "arm": "primary", "version": batch["version"]}
    assert client.post("/v1/predict", json={**request_row, "late": True}).status_code == 422
    assert 'parcelpulse_served_total{arm="primary"} 1.0' in client.get("/metrics").text


def test_shadow_sticky_canary_and_rollback(demo, monkeypatch, tmp_path, request_row):
    run_demo(tmp_path, 42)
    monkeypatch.setenv("RELEASE", str(demo / "release.json"))
    monkeypatch.setenv("CANDIDATE", str(tmp_path / "release.json"))
    ids = [str(i) for i in range(100)]
    candidate_id = next(key for key in ids if bucket(key) < 25)
    primary_id = next(key for key in ids if bucket(key) >= 25)
    for weight, expected in [(0, "primary"), (25, "candidate"), (100, "candidate"), (0, "primary")]:
        monkeypatch.setenv("CANARY_PERCENT", str(weight))
        client = TestClient(create_app())
        for _ in range(2):
            answer = client.post("/v1/predict", json={**request_row, "parcel_id": candidate_id})
            assert answer.json()["arm"] == expected
        if weight == 25:
            control = client.post("/v1/predict", json={**request_row, "parcel_id": primary_id})
            assert control.json()["arm"] == "primary"
        count = 3 if weight == 25 else 2
        assert f"parcelpulse_score_gap_count {count}.0" in client.get("/metrics").text


def test_cloud_retries_use_generation_preconditions(demo, monkeypatch):
    client = Mock()
    inbox, outbox = Mock(), Mock()
    client.bucket.side_effect = {"input": inbox, "output": outbox}.__getitem__
    monkeypatch.setattr(storage, "Client", lambda: client)
    source = inbox.get_blob.return_value
    source.generation = 101
    source.download_as_bytes.return_value = (demo / "dispatch.jsonl").read_bytes()
    upload = outbox.blob.return_value.upload_from_string
    upload.side_effect = [None, PreconditionFailed("already exists")]
    result = cloud_batch(demo / "release.json", "input", "output")
    retry = cloud_batch(demo / "release.json", "input", "output")
    assert result["status"] == "published"
    assert retry["status"] == "already_published"
    assert retry["object"] == result["object"] == f"{result['version']}/101.json"
    source.download_as_bytes.assert_called_with(if_generation_match=101)
    assert all(call.kwargs["if_generation_match"] == 0 for call in upload.call_args_list)
