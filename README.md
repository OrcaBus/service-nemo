Nemo Service
================================================================================

- [Nemo Service](#nemo-service)
  - [New Here? Start Here](#new-here-start-here)
  - [Service Description](#service-description)
    - [Name \& responsibility](#name--responsibility)
    - [Description](#description)
    - [API Endpoints](#api-endpoints)
    - [Consumed Events](#consumed-events)
    - [Published Events](#published-events)
    - [(Internal) Data states \& persistence model](#internal-data-states--persistence-model)
    - [Major Business Rules](#major-business-rules)
    - [Permissions \& Access Control](#permissions--access-control)
    - [Change Management](#change-management)
      - [Versioning strategy](#versioning-strategy)
      - [Release management](#release-management)
  - [Infrastructure \& Deployment](#infrastructure--deployment)
    - [Stateless](#stateless)
    - [CDK Commands](#cdk-commands)
    - [Stacks](#stacks)
  - [Development](#development)
    - [Project Structure](#project-structure)
    - [Setup](#setup)
      - [Requirements](#requirements)
      - [Install Dependencies](#install-dependencies)
      - [First Steps](#first-steps)
    - [Conventions](#conventions)
    - [Linting \& Formatting](#linting--formatting)
    - [Testing](#testing)
  - [Glossary \& References](#glossary--references)


New Here? Start Here
--------------------------------------------------------------------------------

If you are not familiar with AWS, Lambda, EventBridge, or CDK, read the beginner guide first:

- [`docs/beginner-guide.md`](docs/beginner-guide.md)

That guide explains:

- what this service does in plain language
- what "stack" means in this repository
- how Lambda, EventBridge, IAM, and CDK fit together
- how deployment works across toolchain and environment stacks
- which files to read first


Service Description
--------------------------------------------------------------------------------

### Name & responsibility

**Nemo** — a service that automatically runs the nemo-based tidy tools (tidydragen, tidywigits) on workflow completion.

### Description

This service tidies the outputs of a succeeded workflow run with a [nemo](https://github.com/tidywf/nemo)-based tool.
The workflow name decides the tool: [tidydragen](https://github.com/tidywf/tidydragen) for `bclconvert-interop-qc`, `dragen-tso500-ctdna`, `dragen-wgts-dna` and `dragen-wgts-rna`, and [tidywigits](https://github.com/tidywf/tidywigits) for `oncoanalyser-wgts-dna-rna`, `oncoanalyser-wgts-dna`, `oncoanalyser-wgts-rna` and `sash`.
Each tool has its own container-image Lambda, built on the published tool image at a configured version. The Lambda syncs the run's
files from S3 (`<tool>.R s3sync`), tidies them to parquet (`<tool>.R tidy`), and writes them to a new
output folder in S3. It then emits one `NemoRunStateChange` event linking the portal run ID to the
output ID. See [`docs/operations.md`](docs/operations.md) for operating notes.

Tidied output is not a clinical result. It needs review and sign-off by a qualified scientist before any clinical use.

### API Endpoints

This service does not expose any API endpoints. It is purely event-driven.

### Consumed Events

| Name / DetailType            | Source                    | Schema Link | Description                                                                                   |
|------------------------------|---------------------------|-------------|-----------------------------------------------------------------------------------------------|
| `WorkflowRunStateChange`     | `orcabus.workflowmanager` |             | Fired on every state transition of a workflow run. Filtered to `status = SUCCEEDED` and the workflow names in the stage config. |

### Published Events

| Name / DetailType   | Source                | Schema Link | Description                                         |
|---------------------|-----------------------|-------------|-----------------------------------------------------|
| `NemoRunStateChange` | `orcabus.nemo`       | [`NemoRunStateChange.schema.json`](specs/001-nemo-workflow-runner/contracts/NemoRunStateChange.schema.json) | Emitted once when a nemo run ends, `status` `SUCCEEDED` or `FAILED`. The `FAILED` event is the operator alert. |

### (Internal) Data states & persistence model

This service is stateless. No data is persisted.

### Major Business Rules

- Only `SUCCEEDED` workflow runs of configured workflows start a run (EventBridge rule filter). A workflow with no mapping starts no run and is logged.
- Every matching event is a new run, including duplicates and re-deliveries. Each run writes a new output folder `<outputPrefix>/output_date=<YYYY-MM-DD>/output_id=<outputId>/` (for example `v1/output_date=2026-02-09/output_id=<ULID>/`); earlier output is kept. Input is read from `<inputPrefix>/<workflow name>/<portalRunId>/`.
- A failed run is not retried. It emits a `FAILED` event and the Lambda invocation fails. Re-run by re-delivering the event.
- Multiple events can exist for one portal run ID. Consumers use the latest `completedAt`.
- A crash the handler cannot catch (for example out of memory) emits no event. It is visible in Lambda logs and metrics only.

### Permissions & Access Control

No authentication or authorisation controls apply. The service is triggered exclusively via EventBridge rules and does not expose any user-facing interface.

### Change Management

#### Versioning strategy

Manual tagging of git commits following Semantic Versioning (semver) guidelines.

#### Release management

The service employs a fully automated CI/CD pipeline that automatically builds and releases all changes to the `main` branch across `beta`, `gamma`, and `prod` environments.


Infrastructure & Deployment
--------------------------------------------------------------------------------

Infrastructure is managed via CDK. This service has a single CDK entry point: `cdk-stateless`.

### Stateless

- **`tidydragenFunction`, `tidywigitsFunction`** — one ARM64 container-image Lambda per tool, built from `app/Dockerfile` on `ghcr.io/tidywf/<tool>:<version>`, 15 minute timeout, no async retries.
- **`tidydragenRule`, `tidywigitsRule`** — EventBridge rule per tool on `OrcaBusMain` that matches `WorkflowRunStateChange` events with `detail.status = SUCCEEDED` and `detail.workflow.name` in that tool's workflows.
- **Lambda roles** — `events:PutEvents` on the bus, read on the input S3 folders of that tool's workflows only, write on the output S3 prefix (no delete).

### CDK Commands

You can access CDK commands using the `pnpm` wrapper script.

- **`cdk-stateless`**: Used to deploy stacks containing stateless resources (e.g., AWS Lambda), which can be easily redeployed without side effects.

The type of stack to deploy is determined by the context set in the `./bin/deploy.ts` file.

All deployments go through the `DeploymentStackPipeline` construct, which handles cross-account role assumptions and applies the correct per-environment configuration from `config.ts`. Use the pipeline sub-stack path shown below.

Pattern:
```sh
# Deploy a stateless stack
pnpm cdk-stateless deploy -e <stackname>
```

Examples:
```sh
# Deploy the toolchain pipeline stack (sets up CodePipeline in the bastion account)
pnpm cdk-stateless deploy -e OrcaBusStatelessNemoStack

# Manually deploy the HelloWorld stack to the beta (dev) environment
pnpm cdk-stateless deploy OrcaBusStatelessNemoStack/DeploymentPipeline/OrcaBusBeta/NemoStack -e
```

### Stacks

This CDK project manages multiple stacks. The root stack (the only one that does not include `DeploymentPipeline` in its stack ID) is deployed in the toolchain account and sets up a CodePipeline for cross-environment deployments to `beta`, `gamma`, and `prod`.

To list all available stacks, run:

```sh
pnpm cdk-stateless ls
```

Example output:

```sh
OrcaBusStatelessNemoStack
OrcaBusStatelessNemoStack/DeploymentPipeline/OrcaBusBeta/NemoStack  (OrcaBusBeta-NemoStack)
OrcaBusStatelessNemoStack/DeploymentPipeline/OrcaBusGamma/NemoStack (OrcaBusGamma-NemoStack)
OrcaBusStatelessNemoStack/DeploymentPipeline/OrcaBusProd/NemoStack  (OrcaBusProd-NemoStack)
```


### Event Archive

All OrcaBus events are recorded in a universal event archive, partitioned by date:

| Environment | S3 Path |
|-------------|---------|
| Dev | `s3://orcabus-universal-events-archive-843407916570/events/` |
| Prod | `s3://orcabus-universal-events-archive-472057503814/events/` |

Use the archive to replay or inspect past events when debugging or onboarding a new service.


Development
--------------------------------------------------------------------------------

### Project Structure

The root of the project is an AWS CDK project where the main application logic lives inside the `./app` folder.

The project is organized into the following key directories:

- **`./app`**: Contains the main application logic. You can open the code editor directly in this folder, and the application should run independently.

- **`./bin/deploy.ts`**: Serves as the entry point of the application. It initializes the `stateless` root stack. This service has no stateful resources.

- **`./infrastructure`**: Contains the infrastructure code for the project:
  - **`./infrastructure/toolchain`**: Includes the stateless stack deployed in the toolchain account. These stacks primarily set up the CodePipeline for cross-environment deployments.
  - **`./infrastructure/stage`**: Defines the stage stacks for different environments:
    - **`./infrastructure/stage/config.ts`**: Contains environment-specific configuration files (e.g., `beta`, `gamma`, `prod`).
    - **`./infrastructure/stage/deployment-stack.ts`**: The CDK stack entry point for provisioning resources required by the application in `./app`.

- **`.github/workflows/pr-tests.yml`**: Configures GitHub Actions to run tests for `make check` (linting and code style), tests defined in `./test`, and `make test` for the `./app` directory. Modify this file as needed to ensure the tests are properly configured for your environment.

- **`./test`**: Jest assertions on the stack (rule filter, image build arg, scoped IAM, no retries, no alarm). `cdk-nag` runs during `cdk synth`, which `pnpm test` calls.

### Setup

#### Requirements

```sh
node --version
v22.9.0

# Update Corepack (if necessary, as per pnpm documentation)
npm install --global corepack@latest

# Enable Corepack to use pnpm
corepack enable pnpm
```

#### Install Dependencies

To install all required dependencies, run:

```sh
make install
```

#### First Steps

Search for all instances of `TODO:` comments in the codebase and update them as appropriate for your service. This includes replacing placeholder values (such as stack names, GitHub repo, and pipeline names).

### Conventions

### Linting & Formatting

Automated checks are enforced via pre-commit hooks, ensuring only checked code is committed. For details consult the `.pre-commit-config.yaml` file.

Manual, on-demand checking is also available via `make` targets. For details consult the `Makefile` in the root of the project.

To run linting and formatting checks on the root project, use:

```sh
make check
```

To also lint the app (Python), use `check-all` — this is what CI runs:

```sh
make check-all
```

To automatically fix issues with ESLint and Prettier, run:

```sh
make fix
```

### Testing

Unit tests are available for the Lambda handler and Pydantic models. Test code is hosted alongside business logic in `./app/tests/`.

```sh
# Python unit tests (no Docker required)
cd app && make test

# CDK infrastructure tests (requires Docker Desktop to be running)
pnpm test
```

> **Note:** The CDK tests synthesize the Lambda layer using Docker. If Docker is not running, `pnpm test` will fail with `Cannot connect to the Docker daemon`. Start Docker Desktop before running CDK tests locally.


Glossary & References
--------------------------------------------------------------------------------

For general terms and expressions used across OrcaBus services, please see the platform [documentation](https://github.com/OrcaBus/wiki/blob/main/orcabus-platform/README.md#glossary--references).

Service specific terms:

| Term           | Description                                                                                        |
|----------------|----------------------------------------------------------------------------------------------------|
| WRSC           | `WorkflowRunStateChange` — OrcaBus event emitted by the Workflow Manager on every state transition |
| `portalRunId`  | Unique identifier for a workflow run, used to correlate events across services                     |
| `OrcaBusMain`  | The shared AWS EventBridge event bus used by all OrcaBus services                                  |
