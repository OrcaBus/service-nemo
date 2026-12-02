# AGENTS.md

Guidance for AI coding agents working in this repository. Detail lives in `.ai/`.
Read `.ai/context/repo-overview.md` before changing anything.

## Service

**nemo**: A service that automatically runs the nemo-based tidy tools (tidydragen, tidywigits) on workflow completion.

- Consumes: `orcabus.workflowmanager` / `WorkflowRunStateChange`, only `status = SUCCEEDED` for the workflows configured in `infrastructure/stage/config.ts` (see `INCOMING_*` in `infrastructure/stage/constants.ts`)
- Emits: `orcabus.nemo` / `NemoRunStateChange`, one per tidy run end with `status` `SUCCEEDED` or `FAILED` (see `EVENT_SOURCE` and `EVENT_DETAIL_TYPE` in `app/nemo/events.py`, schema in `app/schemas/`)

Keep the two lines above in sync with the code when the events this service consumes or emits
change.

## What this is

An OrcaBus microservice deployed through a CDK pipeline. The application is in `app/`.
Infrastructure is TypeScript CDK (`infrastructure/`, `bin/`, `test/`). For how it works, read
`docs/beginner-guide.md`, then the code.

## Commands

- `make install` installs Node dependencies.
- `make check-all` runs lint and format checks (this is what CI runs). It includes `pnpm audit`,
  which currently fails on a `cross-spawn` advisory in a dev dependency.
- `make fix-all` auto-fixes formatting and lint.
- `pnpm test` type-checks, runs the CDK tests and synthesizes the stack. Synthesis builds the Lambda
  images and pulls the tool images from `ghcr.io`, so it needs Docker running and network access.
- `cd app && make install && make test` runs the app unit tests.

`app/Makefile` must keep the targets `install`, `check`, `test` and `fix`.
CI and the deployment pipeline call them.

## Rules

- Work on a branch. Pre-commit blocks commits to `main`.
- Do not change the Lambda runtime or version, CDK versions or the pnpm version unless asked.
  The `update-dependencies` skill counts as being asked.
- `cdk-nag` must report no errors or warnings. Suppressions need a specific reason.
- Platform rules (event naming, event design, testing) live in the private `OrcaBus/ai-context`
  repo. `.ai/context/platform-rules.md` says how to read them with `gh`.
- Never commit secrets, tokens or credentials. AWS account IDs in bucket names are acceptable.
- Output is never deleted or overwritten. Every run writes a new folder. Do not add `--delete` to
  the upload or `s3:DeleteObject` to a role.
- The Lambda role names `nemo-<tool>` are fixed, because buckets in other accounts may allow them by
  name. Do not rename them.

## Skills

To update out-of-date dependencies, use the `update-dependencies` skill
(`.ai/skills/update-dependencies/SKILL.md`). In Kiro, run it with the `dep-updater` agent
(`.kiro/agents/dep-updater.md`), which holds the command and file permissions the skill needs.
In Claude Code, run `/update-dependencies`; it has no separate permission setup, so review what it
does.

Skills live in `.ai/skills/`. `.kiro/skills/` and `.claude/skills/` hold stubs that point there.
Run `python3 .ai/scripts/check_skills.py` after adding or changing a skill.
