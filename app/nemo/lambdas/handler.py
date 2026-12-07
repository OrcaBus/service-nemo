"""
Nemo Lambda handler.

Receives WorkflowRunStateChange events for succeeded workflow runs, runs nemo on the
run's outputs, and emits one NemoRunStateChange event when the run ends. Failures the
handler can catch emit a FAILED event and are then re-raised. There is no retry and no
duplicate detection: every matching event is a new run with its own output folder.
"""

import json
import logging
from datetime import UTC, datetime
from typing import Any

from pydantic import ValidationError

from nemo import events, runner
from nemo.config import load_config
from nemo.models import FAILED, SUCCEEDED, NemoRunStateChange, WorkflowRunStateChange

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

# Used when no Lambda context is given (unit tests)
_DEFAULT_REMAINING_MS = 15 * 60 * 1000


def _log(message: str, **fields: Any) -> None:
    logger.info(json.dumps({"message": message, **fields}, default=str))


def _remaining_ms(context: Any):
    if context is None:
        return lambda: _DEFAULT_REMAINING_MS
    return context.get_remaining_time_in_millis


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """
    Lambda entrypoint.

    Returns:
        A dict with `status`: "skipped", "rejected" or "SUCCEEDED".

    Raises:
        Exception: the original failure, after a FAILED event has been emitted.
    """
    try:
        wrsc = WorkflowRunStateChange.model_validate(event)
    except ValidationError as exc:
        logger.error(
            json.dumps(
                {"message": "rejected invalid event", "errors": exc.error_count()}
            )
        )
        return {"status": "rejected"}

    # The EventBridge rule filters on status=SUCCEEDED. The handler does not re-check it,
    # so a manual invoke needs only portalRunId and workflow.name, same as the rule input.
    # bssh-to-aws-s3 also needs payload.data.inputs.instrumentRunId, for its input folder.

    config = load_config()
    if wrsc.workflow.name not in config.workflows:
        _log(
            "skipped: workflow is not handled by this tool",
            portal_run_id=wrsc.portalRunId,
            workflow=wrsc.workflow.name,
        )
        return {"status": "skipped"}

    output_id = runner.new_output_id()
    started_at = datetime.now(tz=UTC)
    log_fields = {
        "portal_run_id": wrsc.portalRunId,
        "output_id": output_id,
        "tool": config.tool,
        "nemo_version": config.nemoVersion,
    }
    _log("nemo run started", **log_fields)

    try:
        result = runner.run_nemo(
            portal_run_id=wrsc.portalRunId,
            output_id=output_id,
            workflow_name=wrsc.workflow.name,
            config=config,
            remaining_ms=_remaining_ms(context),
            instrument_run_id=wrsc.instrument_run_id,
        )
    except Exception as exc:
        _log("nemo run failed", status=FAILED, **log_fields)
        summary = (
            str(exc) if isinstance(exc, runner.RunnerError) else type(exc).__name__
        )
        try:
            events.emit_run_event(
                NemoRunStateChange(
                    portalRunId=wrsc.portalRunId,
                    tool=config.tool,
                    outputId=output_id,
                    nemoVersion=config.nemoVersion,
                    workflowName=wrsc.workflow.name,
                    status=FAILED,
                    error=events.truncate_error(summary),
                    startedAt=started_at,
                    completedAt=datetime.now(tz=UTC),
                )
            )
        except Exception:
            logger.exception("failed to emit FAILED event")
        raise

    event_id = events.emit_run_event(
        NemoRunStateChange(
            portalRunId=wrsc.portalRunId,
            tool=config.tool,
            outputId=output_id,
            nemoVersion=config.nemoVersion,
            workflowName=wrsc.workflow.name,
            status=SUCCEEDED,
            outputUri=result.output_uri,
            startedAt=result.started_at,
            completedAt=result.completed_at,
        )
    )
    _log("nemo run succeeded", status=SUCCEEDED, event_id=event_id, **log_fields)
    return {"status": SUCCEEDED, "outputId": output_id, "eventId": event_id}
