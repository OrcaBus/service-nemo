"""Emit the NemoRunStateChange completion event to the OrcaBus event bus."""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Any

import boto3

from nemo.models import ERROR_MAX_LENGTH, NemoRunStateChange

EVENT_SOURCE = "orcabus.nemo"
EVENT_DETAIL_TYPE = "NemoRunStateChange"


@lru_cache(maxsize=1)
def _client() -> Any:
    return boto3.client("events")


def truncate_error(message: str) -> str:
    """Keep the failure summary within the event schema limit."""
    return message[:ERROR_MAX_LENGTH]


def emit_run_event(detail: NemoRunStateChange) -> str:
    """
    Put one NemoRunStateChange event on the bus.

    Returns:
        EventId from the EventBridge response.

    Raises:
        RuntimeError: when EventBridge rejects the event.
    """
    response = _client().put_events(
        Entries=[
            {
                "Source": EVENT_SOURCE,
                "DetailType": EVENT_DETAIL_TYPE,
                "Detail": detail.model_dump_json(exclude_none=True),
                "EventBusName": os.environ.get("EVENT_BUS_NAME", "OrcaBusMain"),
            }
        ]
    )

    if response["FailedEntryCount"] > 0:
        errors = [
            e.get("ErrorMessage", "unknown")
            for e in response["Entries"]
            if "ErrorCode" in e
        ]
        raise RuntimeError(f"EventBridge put_events failed: {errors}")

    return response["Entries"][0]["EventId"]
