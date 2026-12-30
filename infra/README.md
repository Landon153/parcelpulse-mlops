# Deploy ParcelPulse to Google Cloud

Use a dedicated, billing-enabled project, Terraform 1.9 or newer in the 1.x series, Google Cloud CLI and Docker Buildx. The operator needs permissions to enable APIs, create the resources in this module and act as the service accounts. Run commands from the repository root. Applying Terraform creates billable resources. The default backend stores state locally under `infra/`.

![Terraform provisions the authenticated API, scheduled batch job and private storage buckets.](../docs/architecture/deployment.svg)

## Check the plan offline

```bash
terraform -chdir=infra init -backend=false
terraform -chdir=infra fmt -check -recursive
terraform -chdir=infra validate
terraform -chdir=infra test
```

The test suite substitutes a mock Google provider. It exercises bootstrap, digest deployment, scheduling and input validation without cloud credentials.

## Bootstrap

Authenticate with the CLI and Application Default Credentials. Set the project explicitly. The default region is Singapore.

```bash
gcloud auth login
gcloud auth application-default login
export TF_VAR_project_id="your-project-id"
export TF_VAR_region="asia-southeast1"
terraform -chdir=infra init
terraform -chdir=infra plan -out=bootstrap.tfplan
terraform -chdir=infra apply bootstrap.tfplan
```

With no image digest, Terraform creates an Artifact Registry repository, two private versioned buckets and three service accounts. The API reads the packaged model. The batch identity can read the inbox and create objects in the outbox. The scheduler receives permission to invoke the batch job only when enabled.

## Publish one qualified release

Run the local demo first or copy a trusted, approved model into `runs/release.json`. The Docker build checks the model gate. Keep the image tag unique for each build and retain its digest for rollback.

```bash
IMAGE=$(terraform -chdir=infra output -raw image)
TAG=$(git rev-parse --short HEAD)-$(date -u +%Y%m%d%H%M%S)
gcloud auth configure-docker "${TF_VAR_region}-docker.pkg.dev"
docker buildx build --platform linux/amd64 --push -t "$IMAGE:$TAG" .
DIGEST=$(gcloud artifacts docker images describe "$IMAGE:$TAG" \
  --project="$TF_VAR_project_id" --format='value(image_summary.digest)')
echo "$DIGEST"
```

Save the returned digest in `infra/terraform.tfvars` along with the project and caller. Preserve those values for subsequent plans. Omitting a previously configured digest plans removal of the service and job.

```hcl
project_id       = "your-project-id"
region           = "asia-southeast1"
image_digest     = "sha256:REPLACE_WITH_THE_64_HEX_DIGITS"
api_invokers     = ["user:operator@example.com"]
schedule_enabled = false
```

```bash
terraform -chdir=infra plan -out=release.tfplan
terraform -chdir=infra apply release.tfplan
URL=$(terraform -chdir=infra output -raw service_url)
curl -fsS -H "Authorization: Bearer $(gcloud auth print-identity-token)" "$URL/healthz"
```

Cloud Run requires authenticated invocation. The standard image serves a single release. The local two-model exercise in the main README uses a second file supplied at startup.

## Run a batch

```bash
INBOX=$(terraform -chdir=infra output -raw inbox)
OUTBOX=$(terraform -chdir=infra output -raw outbox)
gcloud storage cp runs/dispatch.jsonl "$INBOX/dispatch.jsonl"
gcloud run jobs execute parcelpulse-batch --wait \
  --project="$TF_VAR_project_id" --region="$TF_VAR_region"
gcloud storage ls --recursive "$OUTBOX"
```

The job snapshots the current generation of `dispatch.jsonl` and creates `<release-version>/<generation>.json` once. A repeated run using the same release and generation reports `already_published`. The job holds a full file and its report in memory. Size the input to fit the 1 GiB task limit.

After verifying the first report, set `schedule_enabled = true` and review and apply a new plan. Cloud Scheduler starts the job daily at 06:00 in Asia/Ho_Chi_Minh. Check the Cloud Run job execution log for drift flags and failed runs.

## Rollback and cleanup

To roll back both scoring paths, restore the previous `image_digest` in the variables file, plan and apply. Confirm the old version through `/healthz`. For cleanup, disable scheduling first and inspect `terraform -chdir=infra plan -destroy`. The buckets block destruction while they contain objects. Retain required data and account for noncurrent object generations before cleanup. Project APIs stay enabled when the module is removed.
