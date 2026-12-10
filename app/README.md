# Nemo service application

The Python code that runs inside the Lambda. One Lambda is deployed per tidy tool (`tidydragen`,
`tidywigits`). Both run this same code, selected by the `NEMO_TOOL` environment variable.

For what the service does and how it is deployed, see the [root README](../README.md) and
[`docs/beginner-guide.md`](../docs/beginner-guide.md).

## What it does

On a `WorkflowRunStateChange` event (the EventBridge rule passes only the event `detail`):

1. Validate the event. A missing or unsafe `portalRunId` is rejected and logged.
2. Skip it if `workflow.name` is not one of this tool's workflows.
3. Generate an output ID (ULID).
4. Run `<tool>.R s3sync`, `<tool>.R tidy` (parquet) and `aws s3 sync` to the output folder.
5. Emit one `NemoRunStateChange` event, `SUCCEEDED` or `FAILED`. On failure the handler emits the
   event and then re-raises, so the invocation fails.

There is no retry and no duplicate detection: every matching event is a new run with its own
output folder.

## Layout

| Path                    | Purpose                                                                         |
| ----------------------- | ------------------------------------------------------------------------------- |
| `nemo/lambdas/handler.py` | Entry point (`lambda_handler`). Validates, runs, emits the event, re-raises on failure |
| `nemo/runner.py`        | Builds the S3 URIs, runs the three subprocess steps with timeouts, logs each step |
| `nemo/config.py`        | Reads and validates the Lambda environment into `RunConfig`                     |
| `nemo/events.py`        | Puts `NemoRunStateChange` on the event bus                                      |
| `nemo/models.py`        | Pydantic models for the incoming and outgoing events                            |
| `schemas/`              | JSON schema of the published `NemoRunStateChange` event. Tests check the model against it |
| `Dockerfile`            | Wraps a tool image as a Lambda image, adding the AWS CLI and this code          |
| `tests/`                | Unit tests. Subprocesses and AWS calls are mocked (moto)                        |

## Configuration

Set by the CDK stack on each Lambda. All are required.

| Variable           | Meaning                                                                      |
| ------------------ | ---------------------------------------------------------------------------- |
| `NEMO_TOOL`        | `tidydragen` or `tidywigits`. The Lambda runs `<tool>.R`                     |
| `NEMO_VERSION`     | Tool image version. Recorded in logs and events                              |
| `NEMO_WORKFLOWS` | JSON map of each OrcaBus workflow name this tool handles to its input key prefix. Inputs are read from `<prefix>/<portalRunId>/`, and `bssh-to-aws-s3` from `<prefix>/<instrumentRunId>/<portalRunId>/Reports/` |
| `S3_INPUT_BUCKET` | Bucket inputs are read from |
| `S3_OUTPUT_BUCKET`, `S3_OUTPUT_PREFIX` | Where outputs go: `<prefix>/output_date=<date>/portal_run_id=<portalRunId>/output_id=<outputId>/`. The prefix is the tool name plus the layout version, for example `tidydragen/v1` |
| `EVENT_BUS_NAME`   | Event bus for `NemoRunStateChange`. Defaults to `OrcaBusMain`                |

The real values come from [`infrastructure/stage/config.ts`](../infrastructure/stage/config.ts).

## Develop

```sh
make install   # pip install -r requirements-dev.txt (use a virtualenv)
make test      # pytest with coverage
make check     # ruff, no changes
make fix       # ruff fix and format
```

These four targets are called by CI and the deployment pipeline, so keep their names.

## Build the image locally

The tool images are published for arm64 and amd64. The Lambda uses arm64.

```sh
docker build --platform linux/arm64 \
  --build-arg TOOL_IMAGE=ghcr.io/tidywf/tidydragen \
  --build-arg TOOL_VERSION=<tag> \
  -t nemo-tidydragen .
```

The tool images ship no AWS CLI, which both `s3sync` and the output upload need, so the
`Dockerfile` installs `awscli`. CDK builds the same image at deploy time.

## Logs

Logs are JSON lines. The runner logs, for each step, the command (which contains the S3 URIs)
and its duration, and the handler logs the run start and outcome with `portal_run_id`,
`output_id`, `tool` and `nemo_version`. On a failed step the last 2000 characters of the tool's
stderr are logged, but never put into the event. The event `error` is a short summary only.

Use synthetic data only in tests. Never put real participant data in test buckets.
