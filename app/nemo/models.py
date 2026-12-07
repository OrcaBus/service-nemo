"""
Pydantic models for the nemo service events.

Incoming: WorkflowRunStateChange from orcabus.workflowmanager
Outgoing: NemoRunStateChange emitted by this service, see
app/schemas/NemoRunStateChange.schema.json
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

ERROR_MAX_LENGTH = 1000
ULID_PATTERN = r"^[0-9A-HJKMNP-TV-Z]{26}$"

Tool = Literal["tidydragen", "tidywigits"]

SUCCEEDED = "SUCCEEDED"
FAILED = "FAILED"


# ---- Incoming event models ----


class Workflow(BaseModel):
    """Only the name is used. Other fields in the event are ignored."""

    model_config = ConfigDict(extra="ignore")

    name: str = Field(min_length=1)


class WorkflowRunStateChange(BaseModel):
    """
    The detail of a workflow run event. Only portalRunId, workflow.name and the instrument run ID in the payload are used.

    The EventBridge rule passes only `$.detail` to the Lambda, so an automatic run and a manual
    invoke share this one shape. Everything else is ignored. The rule filters on status, so
    status is not checked here.
    """

    model_config = ConfigDict(extra="ignore")

    portalRunId: str
    workflow: Workflow
    payload: dict[str, Any] | None = None

    @property
    def instrument_run_id(self) -> str | None:
        """
        Instrument run ID from `payload.data.inputs.instrumentRunId`. Only the bssh-to-aws-s3
        input path needs it.
        """
        data = (self.payload or {}).get("data")
        inputs = data.get("inputs") if isinstance(data, dict) else None
        value = inputs.get("instrumentRunId") if isinstance(inputs, dict) else None
        return value if isinstance(value, str) and value else None

    @field_validator("portalRunId")
    @classmethod
    def portal_run_id_is_path_safe(cls, value: str) -> str:
        """The portal run ID is used in S3 paths, so it must not escape its folder."""
        if not value or "/" in value or ".." in value:
            raise ValueError("portalRunId must be non-empty and contain no '/' or '..'")
        return value


# ---- Outgoing event models ----


class NemoRunStateChange(BaseModel):
    """Emitted once when a nemo run ends (success or failure)."""

    version: Literal["1"] = "1"
    portalRunId: str = Field(min_length=1)
    tool: Tool
    outputId: str = Field(pattern=ULID_PATTERN)
    nemoVersion: str = Field(min_length=1)
    workflowName: str
    status: Literal["SUCCEEDED", "FAILED"]
    outputUri: str | None = Field(default=None, pattern=r"^s3://")
    error: str | None = Field(default=None, max_length=ERROR_MAX_LENGTH)
    startedAt: datetime
    completedAt: datetime

    @model_validator(mode="after")
    def outcome_fields_match_status(self) -> NemoRunStateChange:
        if self.status == SUCCEEDED:
            if self.outputUri is None or self.error is not None:
                raise ValueError("SUCCEEDED requires outputUri and no error")
        elif self.error is None or self.outputUri is not None:
            raise ValueError("FAILED requires error and no outputUri")
        return self
