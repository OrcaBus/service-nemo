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
    Input folder:  s3://<inputBucket>/<inputPrefix>/<OrcaBus workflow name>/<portalRunId>/
    Output folder: s3://<outputBucket>/<outputPrefix>/output_date=<YYYY-MM-DD>/output_id=<outputId>/
    One Lambda runs one tool image. `workflows` holds the OrcaBus workflow names it handles.
    """

    tool: Tool
    nemoVersion: str = Field(min_length=1)
    inputBucket: str = Field(min_length=1)
    inputPrefix: str
    outputBucket: str = Field(min_length=1)
    outputPrefix: str
    workflows: list[str] = Field(min_length=1)

    @field_validator("inputPrefix", "outputPrefix")
    @classmethod
    def strip_slashes_and_require_value(cls, value: str) -> str:
        value = value.strip("/")
        if not value:
            raise ValueError("prefix must not be empty")
        return value


def _require(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise ConfigError(f"Missing required environment variable {name}")
    return value


def load_config() -> RunConfig:
    """Build RunConfig from NEMO_TOOL, NEMO_VERSION, S3_{INPUT,OUTPUT}_{BUCKET,PREFIX}, NEMO_WORKFLOWS."""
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
            inputPrefix=_require("S3_INPUT_PREFIX"),
            outputBucket=_require("S3_OUTPUT_BUCKET"),
            outputPrefix=_require("S3_OUTPUT_PREFIX"),
            workflows=workflows,
        )
    except ValidationError as exc:
        raise ConfigError(f"Invalid run configuration: {exc}") from exc
