# ParcelPulse

A dispatch team has time to review one parcel in ten. Which shipments should they check before the trucks leave?

ParcelPulse ranks parcels by their probability of missing the promised delivery time. It trains on completed trips, tests the model on later dispatches, and runs the same scoring code in FastAPI and a scheduled batch job. A simulated storm shows what operators can spot before delivery labels arrive.

## Run the demo

Use Python 3.12 and [uv](https://docs.astral.sh/uv/) from the repository root.

```bash
uv sync --locked --extra dev --extra cloud
source .venv/bin/activate
python -m parcelpulse demo
```

The demo generates 6,000 completed trips and two 500-parcel dispatch files under `runs/`. It writes a versioned model, a local serving copy at `runs/release.json`, and two ranked reports. Rerunning the demo replaces its generated files. Use `--output runs/experiment` for a separate run.

```mermaid
flowchart LR
    A[Completed trips] --> B[Time split and label checks]
    B --> C[Compare feature sets]
    C --> D{Holdout gate}
    D -->|Pass| E[Versioned release]
    D -->|Fail| F[Rejected run record]
    E --> G[FastAPI]
    E --> H[Batch scorer]
    I[Dispatch events] --> G
    I --> H
    G --> J[Risk score and model version]
    H --> K[Review queue and drift report]
```

### What to look for

The seed-17 demo produced these results on synthetic data. The simulated delays depend on weather and depot congestion, so this experiment tests the release pipeline under known conditions. A real depot would need its own validation data.

| Measure | Result |
| --- | ---: |
| Late deliveries in the final window | 346 of 1,200 |
| Late deliveries among the 120 highest scores | 113 of 120 |
| Average precision | 0.848 |
| Brier score | 0.098 |
| Rainfall drift index, regular batch | 0.016 |
| Rainfall drift index, storm batch | 5.499 |

Inspect `runs/dispatch-report.json` for the ranked queue and `runs/storm-report.json` for the shift in rainfall. The population stability index (PSI) compares each input distribution with training bins. Values at or above 0.2 trigger a review flag. Check weather reports and input units before attributing a change to the model. Accuracy after the storm requires completed deliveries.

## Score one parcel

```bash
RELEASE=runs/release.json uvicorn parcelpulse.api:create_app --factory --port 8080
```

In a second terminal, send a dispatch from the generated batch.

```bash
head -n 1 runs/dispatch.jsonl | curl -fsS --json @- http://127.0.0.1:8080/v1/predict
```

The response includes the parcel ID, late probability, release version and serving arm. Visit `/docs` for the input schema, `/healthz` for active releases and `/metrics` for per-process Prometheus counters and histograms.

### Try a rollout

Train a second release and restart the server with both files.

```bash
python -m parcelpulse demo --seed 42 --output runs/candidate
RELEASE=runs/release.json CANDIDATE=runs/candidate/release.json CANARY_PERCENT=25 \
  uvicorn parcelpulse.api:create_app --factory --port 8080
```

With a candidate loaded, both models score every request. A stable hash of the parcel ID assigns the response to a rollout arm. Use 0 for shadow evaluation, 25 for roughly one quarter of IDs, and 100 for all candidate responses. Compare `parcelpulse_score_gap` and `parcelpulse_served_total` while replaying dispatches. Restart with only the primary to roll back. The batch scorer always uses the release specified for the job.

## Train on your own files

Supply UTF-8 JSON Lines with one unique parcel ID per file. Each dispatch uses the following shape.

```json
{"parcel_id":"box-104","dispatched_at":"2025-05-08T00:00:00Z","distance_km":353.37,"promised_hours":10.51,"queue_minutes":107,"rain_mm":19.12}
```

Use the transit budget remaining at dispatch for `promised_hours`, time already spent in the queue for `queue_minutes`, and rainfall known at dispatch for `rain_mm`. Training history adds a timezone-aware `delivered_at` timestamp. Delivery after the dispatch time plus the promised hours counts as late.

```bash
python -m parcelpulse train --history runs/history.jsonl --output runs/releases
python -m parcelpulse batch --release runs/release.json \
  --input runs/dispatch.jsonl --output runs/review.json
```

For a custom training run, pass `runs/releases/<version>.json` from the training output to `--release`. The standalone train command keeps the active serving copy under operator control.

1. Split by dispatch time at 60% and 80%. Exclude training and validation deliveries completed after their respective windows close. Each window needs at least 50 rows with both outcomes.
2. Fit logistic regression on the four raw features and a second version with weather interactions. Select by validation average precision. Only the winner sees the final window for evaluation.
3. Require final average precision to beat the late rate by at least 0.10. The JSON record captures the input checksum, scaler, coefficients, split counts, evaluation and reference bins. A rejected run exits with status 1 and the serving code refuses to load it.

## Deployment and checks

The [Terraform guide](infra/README.md) covers Google Cloud Run, private storage, a scheduled scoring job and rollback by image digest. Local use requires no cloud account.

```bash
ruff check .
ruff format --check .
pytest -q
terraform -chdir=infra init -backend=false
terraform -chdir=infra validate
terraform -chdir=infra test
```

The [CI workflow](.github/workflows/verify.yml) checks Python 3.11–3.13, exercises the packaged API on Python 3.12 and runs mock Terraform plans.

## Design references

[FraudStream](https://github.com/hiendat04/fraudstream) informed the shared feature pipeline. [E-Wallet Data & AI](https://github.com/HuyyGiaa/ewallet-data-ai-platform) inspired the temporal validation workflow, and [RecSys-MLops](https://github.com/itsmekhoathekid/RecSys-MLops) informed shadow and canary routing. [Databricks MLOps Stacks](https://github.com/databricks/mlops-stacks) provided a reference for testing deployment configuration alongside model code.
