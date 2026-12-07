"""Tests for the nemo Lambda handler. The runner and event emission are mocked."""

import json
from datetime import UTC, datetime
from unittest.mock import patch

import pytest
from jsonschema import Draft202012Validator

from nemo import runner
from nemo.lambdas.handler import lambda_handler
from nemo.runner import RunnerError, RunResult
from tests.conftest import PORTAL_RUN_ID, WORKFLOW_NAME


def _output_uri(output_id):
    return f"s3://test-output-bucket/v0.0.1-test/output_date=2026-02-09/portal_run_id={PORTAL_RUN_ID}/output_id={output_id}/"


def _result(output_id):
    now = datetime.now(tz=UTC)
    return RunResult(output_id, "s3://in/", _output_uri(output_id), now, now)


@pytest.fixture
def emitted():
    """Capture NemoRunStateChange details instead of calling EventBridge."""
    with patch(
        "nemo.lambdas.handler.events.emit_run_event", return_value="evt-1"
    ) as mock:
        yield mock


def _fake_run(**kwargs):
    return _result(kwargs["output_id"])


def test_success_emits_one_succeeded_event(
    run_env, sample_wrsc_event, emitted, contract_schema
):
    with patch("nemo.lambdas.handler.runner.run_nemo", side_effect=_fake_run) as run:
        result = lambda_handler(sample_wrsc_event, None)

    assert result["status"] == "SUCCEEDED"
    run.assert_called_once()
    assert run.call_args.kwargs["portal_run_id"] == "20260312abcd1234"
    emitted.assert_called_once()
    detail = emitted.call_args.args[0]
    assert detail.status == "SUCCEEDED"
    assert detail.portalRunId == "20260312abcd1234"  # pragma: allowlist secret
    assert detail.outputId == result["outputId"]
    assert detail.nemoVersion == "0.0.1-test"
    assert detail.outputUri == _output_uri(result["outputId"])
    Draft202012Validator(contract_schema).validate(
        json.loads(detail.model_dump_json(exclude_none=True))
    )


def test_event_without_status_is_processed(run_env, sample_wrsc_event, emitted):
    """Manual invoke: the status filter lives in the rule, so status is not required."""
    del sample_wrsc_event["status"]
    with patch("nemo.lambdas.handler.runner.run_nemo", side_effect=_fake_run) as run:
        result = lambda_handler(sample_wrsc_event, None)
    assert result["status"] == "SUCCEEDED"
    run.assert_called_once()
    emitted.assert_called_once()


def test_minimal_manual_payload_is_processed(run_env, emitted):
    """Manual invoke: only portalRunId and workflow.name, same shape the rule sends."""
    payload = {"portalRunId": PORTAL_RUN_ID, "workflow": {"name": WORKFLOW_NAME}}
    with patch("nemo.lambdas.handler.runner.run_nemo", side_effect=_fake_run) as run:
        result = lambda_handler(payload, None)
    assert result["status"] == "SUCCEEDED"
    assert run.call_args.kwargs["portal_run_id"] == PORTAL_RUN_ID
    emitted.assert_called_once()


def test_instrument_run_id_from_payload_reaches_the_runner(
    run_env, sample_wrsc_event, emitted
):
    """bssh-to-aws-s3 reads its input folder by instrument run ID, taken from payload.data.inputs."""
    sample_wrsc_event["payload"] = {"data": {"inputs": {"instrumentRunId": "instr-1"}}}
    with patch("nemo.lambdas.handler.runner.run_nemo", side_effect=_fake_run) as run:
        lambda_handler(sample_wrsc_event, None)
    assert run.call_args.kwargs["instrument_run_id"] == "instr-1"


def test_instrument_run_id_is_none_without_payload(run_env, sample_wrsc_event, emitted):
    with patch("nemo.lambdas.handler.runner.run_nemo", side_effect=_fake_run) as run:
        lambda_handler(sample_wrsc_event, None)
    assert run.call_args.kwargs["instrument_run_id"] is None


def test_unmapped_workflow_is_skipped_and_logged(
    run_env, sample_wrsc_event, emitted, caplog
):
    sample_wrsc_event["workflow"]["name"] = "unmapped"
    caplog.set_level("INFO")
    with patch("nemo.lambdas.handler.runner.run_nemo") as run:
        result = lambda_handler(sample_wrsc_event, None)
    assert result["status"] == "skipped"
    run.assert_not_called()
    emitted.assert_not_called()
    assert "not handled by this tool" in caplog.text


def test_missing_portal_run_id_is_rejected_and_logged(
    run_env, sample_wrsc_event, emitted, caplog
):
    del sample_wrsc_event["portalRunId"]
    with patch("nemo.lambdas.handler.runner.run_nemo") as run:
        result = lambda_handler(sample_wrsc_event, None)
    assert result["status"] == "rejected"
    run.assert_not_called()
    emitted.assert_not_called()
    assert "rejected invalid event" in caplog.text


@pytest.mark.parametrize(
    "error",
    [
        RunnerError("no parsable input files found"),
        RunnerError("nemo tidy timed out"),
        RunnerError("output upload failed with exit code 1"),
        OSError(28, "No space left on device"),
    ],
)
def test_failure_emits_one_failed_event_then_raises(
    run_env, sample_wrsc_event, emitted, contract_schema, error
):
    with (
        patch("nemo.lambdas.handler.runner.run_nemo", side_effect=error),
        pytest.raises(type(error)),
    ):
        lambda_handler(sample_wrsc_event, None)

    emitted.assert_called_once()
    detail = emitted.call_args.args[0]
    assert detail.status == "FAILED"
    assert detail.outputUri is None
    assert detail.error
    Draft202012Validator(contract_schema).validate(
        json.loads(detail.model_dump_json(exclude_none=True))
    )


def test_failed_event_error_hides_unexpected_exception_text(
    run_env, sample_wrsc_event, emitted
):
    with (
        patch(
            "nemo.lambdas.handler.runner.run_nemo",
            side_effect=ValueError("s3://secret/path"),
        ),
        pytest.raises(ValueError),
    ):
        lambda_handler(sample_wrsc_event, None)
    assert emitted.call_args.args[0].error == "ValueError"


def test_original_error_raised_even_if_failed_event_cannot_be_sent(
    run_env, sample_wrsc_event
):
    with (
        patch("nemo.lambdas.handler.runner.run_nemo", side_effect=RunnerError("boom")),
        patch(
            "nemo.lambdas.handler.events.emit_run_event",
            side_effect=RuntimeError("bus down"),
        ),
        pytest.raises(RunnerError),
    ):
        lambda_handler(sample_wrsc_event, None)


def test_rerun_gets_new_output_id_and_new_event(run_env, sample_wrsc_event, emitted):
    with patch("nemo.lambdas.handler.runner.run_nemo", side_effect=_fake_run):
        first = lambda_handler(sample_wrsc_event, None)
        second = lambda_handler(sample_wrsc_event, None)
    assert first["outputId"] != second["outputId"]
    assert emitted.call_count == 2
    assert {c.args[0].portalRunId for c in emitted.call_args_list} == {
        "20260312abcd1234"  # pragma: allowlist secret
    }


def test_logs_include_run_ids_and_version(run_env, sample_wrsc_event, emitted, caplog):
    caplog.set_level("INFO")
    with patch("nemo.lambdas.handler.runner.run_nemo", side_effect=_fake_run):
        result = lambda_handler(sample_wrsc_event, None)
    started = next(r for r in caplog.records if "nemo run started" in r.getMessage())
    fields = json.loads(started.getMessage())
    assert fields["portal_run_id"] == "20260312abcd1234"
    assert fields["output_id"] == result["outputId"]
    assert fields["nemo_version"] == "0.0.1-test"


def test_new_output_id_is_a_ulid():
    assert len(runner.new_output_id()) == 26
