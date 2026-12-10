# Beginner Guide

This guide explains the Nemo service for someone new to it, or new to AWS, EventBridge and CDK.
For day-to-day operation (changing versions, running by hand, failures, cross-account buckets),
see [`operations.md`](operations.md).

- [1. What the service does](#1-what-the-service-does)
- [2. The flow from event to output](#2-the-flow-from-event-to-output)
- [3. Concepts you need](#3-concepts-you-need)
- [4. Where things live](#4-where-things-live)
- [5. Where to change things](#5-where-to-change-things)
- [6. The S3 layout](#6-the-s3-layout)
- [7. The event this service publishes](#7-the-event-this-service-publishes)
- [8. The AWS resources created](#8-the-aws-resources-created)
- [9. How deployment works](#9-how-deployment-works)
- [10. Local development](#10-local-development)
- [11. Things that are easy to misunderstand](#11-things-that-are-easy-to-misunderstand)
- [12. Reading order](#12-reading-order)

## 1. What the service does

When a workflow run finishes successfully on the platform, this service tidies its output files
into parquet tables, with no manual step.

It uses two tools from the [nemo](https://github.com/tidywf/nemo) family. Which one runs depends
on the workflow name:

| Tool                                               | Workflows                                                                                              |
| -------------------------------------------------- | ------------------------------------------------------------------------------------------------------ |
| [tidydragen](https://github.com/tidywf/tidydragen) | `bssh-to-aws-s3`, `bclconvert-interop-qc`, `dragen-tso500-ctdna`, `dragen-wgts-dna`, `dragen-wgts-rna` |
| [tidywigits](https://github.com/tidywf/tidywigits) | `oncoanalyser-wgts-dna-rna`, `oncoanalyser-wgts-dna`, `oncoanalyser-wgts-rna`, `sash`                  |

The service has no API and no database. It is purely event-driven and stateless: an event comes
in, a Lambda runs, files are written to S3 and another event goes out.

Tidied output is not a clinical result. It needs review and sign-off by a qualified scientist
before any clinical use.

## 2. The flow from event to output

```text
Workflow Manager
   │  WorkflowRunStateChange (status SUCCEEDED, workflow name, portalRunId)
   ▼
OrcaBusMain event bus
   │  one EventBridge rule per tool, matching only that tool's workflow names
   ▼
Lambda  (tidydragen or tidywigits, same code, different image)
   1. validate the event, skip if the workflow is not this tool's
   2. generate an output ID (ULID)
   3. <tool>.R s3sync   input bucket  ──►  local /tmp
   4. <tool>.R tidy     /tmp input    ──►  /tmp output (parquet)
   5. aws s3 sync       /tmp output   ──►  output bucket
   6. emit NemoRunStateChange (SUCCEEDED, or FAILED if any step failed)
   ▼
OrcaBusMain event bus
```

Key facts:

- A run must finish inside one Lambda invocation (15 minutes).
- Every matching event is a new run. Duplicates and re-deliveries each write a new output folder.
  Nothing is overwritten or deleted.
- A failed run is not retried. It emits a `FAILED` event, which is the operator alert, and the
  invocation fails.

## 3. Concepts you need

**EventBridge and the OrcaBus bus.** Services publish events to a shared bus (`OrcaBusMain`). A
rule is a filter on that bus that sends matching events to a target. Here the target is a Lambda.
The rule passes only the event's `detail` to the Lambda.

**Lambda container image.** A Lambda can run from a Docker image. Here the image is built on a
published tool image (`ghcr.io/tidywf/tidydragen` or `tidywigits`), because the tools are R
programs that a plain Python Lambda could not run. `app/Dockerfile` adds the Python handler and
the AWS CLI on top.

**IAM role.** What a Lambda is allowed to do. Each tool has its own role with the narrowest
possible access: read only its own workflows' input prefixes, write only under its own output
prefix, and no delete.

**CDK and stacks.** The infrastructure is written in TypeScript with AWS CDK, which generates
CloudFormation. A stack is one deployable unit. This repo has two levels: a toolchain stack that
sets up the CI/CD pipeline, and a stage stack (`NemoStack`) with the actual resources, deployed
to `beta`, `gamma` and `prod`.

**cdk-nag.** A check that runs during `cdk synth` and fails the build on insecure patterns. Any
suppression needs a specific reason.

## 4. Where things live

| Path                                       | What it is                                                    |
| ------------------------------------------ | ------------------------------------------------------------- |
| `app/nemo/lambdas/handler.py`              | Lambda entry point                                            |
| `app/nemo/runner.py`                       | Runs the three steps, builds the S3 URIs, logs each step      |
| `app/nemo/config.py`                       | Reads the Lambda environment                                  |
| `app/nemo/events.py`, `app/nemo/models.py` | Emits the event, and the event models                         |
| `app/schemas/`                             | JSON schema of the published event                            |
| `app/Dockerfile`                           | Wraps a tool image as a Lambda image                          |
| `infrastructure/stage/config.ts`           | Per-stage values: tool versions, workflows, buckets, prefixes |
| `infrastructure/stage/deployment-stack.ts` | The stage stack: Lambdas, roles, rules, outputs               |
| `infrastructure/stage/constants.ts`        | Event names, default sizing, timeout                          |
| `infrastructure/toolchain/`                | The pipeline that deploys the stage stack to each environment |
| `bin/deploy.ts`                            | CDK entry point                                               |
| `test/`                                    | Jest tests on the stack (run `cdk-nag` too)                   |
| `app/tests/`                               | Python unit tests                                             |
| `docs/`                                    | This guide and the operations guide                           |

## 5. Where to change things

| I want to…                     | Change                                                                                                                 |
| ------------------------------ | ---------------------------------------------------------------------------------------------------------------------- |
| Use a new tool image version   | `version` of the tool in `TOOLS` in `config.ts` (or `toolVersions` for one stage)                                      |
| Handle a new workflow          | Add a line to `getWorkflowConfig` in `config.ts`: its tool and input prefix                                            |
| Change a bucket or prefix      | `STAGE_CONFIG[stage]` in `config.ts`                                                                                   |
| Bump the output layout version | The prefix in `TOOL_OUTPUT_PREFIXES` in `config.ts`, for example `tidydragen/v2`                                       |
| Change memory or `/tmp` size   | `DEFAULT_MEMORY_MB`, `DEFAULT_EPHEMERAL_STORAGE_MB` in `constants.ts`, or `memoryMb` and `ephemeralStorageMb` per tool |
| Change what a run does         | `app/nemo/runner.py` and `app/nemo/lambdas/handler.py`                                                                 |

A tool image version change needs only a config edit and a redeploy. A workflow has one tool only,
because `getWorkflowConfig` keys by workflow name.

## 6. The S3 layout

Input, read from the input bucket:

```text
<workflow prefix>/<portalRunId>/
```

The workflow prefix is set per workflow in `getWorkflowConfig` in `config.ts`. `bssh-to-aws-s3` is the
exception. It is read from `<workflow prefix>/<instrumentRunId>/<portalRunId>/Reports/`, where `instrumentRunId` comes from
`payload.data.inputs.instrumentRunId` of the event.

Output, written to the output bucket. The prefix is the tool name plus the layout version:

```text
<tool>/<version>/output_date=<YYYY-MM-DD>/portal_run_id=<portalRunId>/output_id=<outputId>/
e.g. tidydragen/v1/output_date=2026-02-09/portal_run_id=<portalRunId>/output_id=01J9ZQ…/
```

The output uses Hive-style partitions, so tools such as Athena and DuckDB can filter by date and
output ID. The date is the UTC start date of the run. Each run gets a new `outputId`, so an older
run's output is never touched.

## 7. The event this service publishes

`NemoRunStateChange` from `orcabus.nemo`, one per run, on success or failure. It links the
`portalRunId` to the `outputId`.

| Field                      | Meaning                                          |
| -------------------------- | ------------------------------------------------ |
| `portalRunId`              | The triggering workflow run                      |
| `tool`                     | `tidydragen` or `tidywigits`                     |
| `outputId`                 | ULID of this run, also in the output folder name |
| `nemoVersion`              | Version (image tag) of the tool that ran         |
| `workflowName`             | The triggering workflow                          |
| `status`                   | `SUCCEEDED` or `FAILED`                          |
| `outputUri`                | Output folder, only when `SUCCEEDED`             |
| `error`                    | Short failure summary, only when `FAILED`        |
| `startedAt`, `completedAt` | UTC timestamps                                   |

The full contract is [`app/schemas/NemoRunStateChange.schema.json`](../app/schemas/NemoRunStateChange.schema.json).
If a run is delivered more than once there will be several events for one `portalRunId`. Consumers
should use the latest `completedAt`.

## 8. The AWS resources created

Per tool (`tidydragen`, `tidywigits`), in the stage stack:

| Resource         | Notes                                                                                                                 |
| ---------------- | --------------------------------------------------------------------------------------------------------------------- |
| Lambda function  | ARM64 container image, 15 minute timeout, no async retries                                                            |
| IAM role         | Named `nemo-<tool>`, least-privilege S3 access, `events:PutEvents` on the bus                                         |
| EventBridge rule | On `OrcaBusMain`: source `orcabus.workflowmanager`, `WorkflowRunStateChange`, `SUCCEEDED`, this tool's workflow names |
| Stack output     | `<tool>RoleArn`, for allowing the role in buckets owned by another account                                            |

The stack creates no alarm and no notification topic. The `FAILED` event is the alert: subscribe
with your own EventBridge rule if you want notifications.

## 9. How deployment works

There are two layers:

1. **Toolchain stack** (`OrcaBusStatelessNemoStack`), deployed in the toolchain account. It sets
   up a CodePipeline.
2. **Stage stack** (`NemoStack`), deployed by that pipeline to `beta`, `gamma` and `prod` on every
   merge to `main`. This is where the Lambdas, roles and rules live.

CDK builds the Lambda images from `app/Dockerfile` during deployment, pulling the tool image from
`ghcr.io`. A tag that does not exist fails the image build, and nothing is promoted.

Useful commands:

```sh
pnpm cdk-stateless ls                 # list the stacks
pnpm cdk-stateless synth              # generate the templates, runs cdk-nag
```

Deployments normally go through the pipeline. See the root [README](../README.md) for the manual
deploy commands.

## 10. Local development

```sh
make install                          # Node dependencies
cd app && make install && cd ..       # Python dependencies, use a virtualenv

make check-all                        # lint and format checks, what CI runs
make fix-all                          # auto-fix

cd app && make test                   # Python unit tests, no Docker needed
pnpm test                             # type-check, Jest, and cdk synth (Docker must be running)
```

Pre-commit blocks commits to `main`, so work on a branch. Use synthetic data only in tests and
test runs. Never put real participant data in test buckets.

## 11. Things that are easy to misunderstand

- **"Two Lambdas means two codebases."** No. Both run the same code. The image underneath and the
  `NEMO_TOOL` variable are what differ.
- **"The handler checks the workflow status."** No. The EventBridge rule filters on `SUCCEEDED`,
  so a manual invoke needs only `portalRunId` and `workflow.name`.
- **"A re-run overwrites the old output."** No. Every run has a new `outputId` and folder.
- **"A failed run retries by itself."** No. Re-run by invoking the Lambda or replaying the event.
- **"A crash always produces a `FAILED` event."** Only failures the handler can catch do. An
  out-of-memory kill or a hard timeout emits no event, and shows only in Lambda logs and metrics.
- **"The role's own permissions are enough for a bucket in another account."** No. The bucket
  owner must also allow the role in the bucket policy.

## 12. Reading order

1. This guide.
2. `infrastructure/stage/config.ts`, to see what is configured per stage.
3. `infrastructure/stage/deployment-stack.ts`, to see what is created.
4. `app/nemo/lambdas/handler.py`, then `app/nemo/runner.py`, to see what a run does.
5. [`operations.md`](operations.md), to learn how to operate it.
