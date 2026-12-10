"""Per-stage run configuration, read from the Lambda environment."""

from __future__ import annotations

import json
import os

from pydantic import BaseModel, Field, ValidationError, field_validator

from nemo.models import Tool


class ConfigError(RuntimeError):
    """Raised when the Lambda environment is missing or has invalid configuration."""


class RunConfig(BaseModel):
    """
    Input folder:  s3://<inputBucket>/<workflow prefix>/<portalRunId>/
                   bssh-to-aws-s3 instead: <workflow prefix>/<instrumentRunId>/<portalRunId>/Reports/
    Output folder: s3://<outputBucket>/<outputPrefix>/output_date=<YYYY-MM-DD>/portal_run_id=<portalRunId>/output_id=<outputId>/
    One Lambda runs one tool image. `workflows` maps each OrcaBus workflow name it handles
    to the key prefix its run inputs are read from.
    """

    tool: Tool
    nemoVersion: str = Field(min_length=1)
    inputBucket: str = Field(min_length=1)
    outputBucket: str = Field(min_length=1)
    outputPrefix: str
    workflows: dict[str, str] = Field(min_length=1)

    @field_validator("outputPrefix")
    @classmethod
    def strip_slashes_and_require_value(cls, value: str) -> str:
        value = value.strip("/")
        if not value:
            raise ValueError("prefix must not be empty")
        return value

    @field_validator("workflows")
    @classmethod
    def strip_workflow_prefixes(cls, value: dict[str, str]) -> dict[str, str]:
        stripped = {name: prefix.strip("/") for name, prefix in value.items()}
        if not all(stripped.values()):
            raise ValueError("workflow prefix must not be empty")
        return stripped


def _require(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise ConfigError(f"Missing required environment variable {name}")
    return value


def load_config() -> RunConfig:
    """Build RunConfig from NEMO_TOOL, NEMO_VERSION, S3_{INPUT,OUTPUT}_BUCKET, S3_OUTPUT_PREFIX, NEMO_WORKFLOWS."""
    raw_workflows = _require("NEMO_WORKFLOWS")
    try:
        workflows = json.loads(raw_workflows)
    except json.JSONDecodeError as exc:
        raise ConfigError(f"NEMO_WORKFLOWS is not valid JSON: {exc.msg}") from exc

    try:
        return RunConfig(
            tool=_require("NEMO_TOOL"),
            nemoVersion=_require("NEMO_VERSION"),
            inputBucket=_require("S3_INPUT_BUCKET"),
            outputBucket=_require("S3_OUTPUT_BUCKET"),
            outputPrefix=_require("S3_OUTPUT_PREFIX"),
            workflows=workflows,
        )
    except ValidationError as exc:
        raise ConfigError(f"Invalid run configuration: {exc}") from exc
