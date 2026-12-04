from datetime import UTC, datetime

import pytest
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from nemo.models import NemoRunStateChange, WorkflowRunStateChange

OUTPUT_ID = "01HZX3Q8E7K9M2N4P6R8T0V2W4"  # pragma: allowlist secret
NOW = datetime(2026, 3, 12, tzinfo=UTC)


def _detail(**overrides):
    base = {
        "portalRunId": "20260312abcd1234",  # pragma: allowlist secret
        "tool": "tidydragen",
        "outputId": OUTPUT_ID,
        "nemoVersion": "0.0.1-test",
        "workflowName": "test-workflow",
        "startedAt": NOW,
        "completedAt": NOW,
    }
    return base | overrides


def _validate(contract_schema, model):
    import json

    Draft202012Validator(contract_schema).validate(
        json.loads(model.model_dump_json(exclude_none=True))
    )


def test_succeeded_event_matches_contract(contract_schema):
    model = NemoRunStateChange(**_detail(status="SUCCEEDED", outputUri="s3://b/p/run/"))
    _validate(contract_schema, model)


def test_failed_event_matches_contract(contract_schema):
    model = NemoRunStateChange(**_detail(status="FAILED", error="nemo tidy failed"))
    _validate(contract_schema, model)


@pytest.mark.parametrize(
    "overrides",
    [
        {"status": "FAILED", "error": "x", "outputUri": "s3://b/p/"},
        {"status": "SUCCEEDED", "outputUri": "s3://b/p/", "error": "x"},
        {"status": "SUCCEEDED"},
        {"status": "FAILED"},
        {"status": "SUCCEEDED", "outputUri": "s3://b/p/", "outputId": "not-a-ulid"},
        {"status": "FAILED", "error": "x" * 1001},
    ],
)
def test_invalid_combinations_rejected(overrides):
    with pytest.raises(ValidationError):
        NemoRunStateChange(**_detail(**overrides))


@pytest.mark.parametrize("bad", ["", "a/b", "..", "x..y"])
def test_portal_run_id_must_be_path_safe(sample_wrsc_event, bad):
    sample_wrsc_event["portalRunId"] = bad
    with pytest.raises(ValidationError):
        WorkflowRunStateChange.model_validate(sample_wrsc_event)


def test_full_detail_is_accepted_and_extra_fields_ignored(sample_wrsc_event):
    wrsc = WorkflowRunStateChange.model_validate(sample_wrsc_event)
    assert wrsc.portalRunId == sample_wrsc_event["portalRunId"]
    assert wrsc.workflow.name == sample_wrsc_event["workflow"]["name"]


def test_minimal_manual_payload_is_accepted():
    wrsc = WorkflowRunStateChange.model_validate(
        {"portalRunId": "run1", "workflow": {"name": "wf"}}
    )
    assert (wrsc.portalRunId, wrsc.workflow.name) == ("run1", "wf")


@pytest.mark.parametrize(
    "payload",
    [
        {"workflow": {"name": "wf"}},
        {"portalRunId": "run1"},
        {"portalRunId": "run1", "workflow": {"name": ""}},
    ],
)
def test_missing_required_fields_are_rejected(payload):
    with pytest.raises(ValidationError):
        WorkflowRunStateChange.model_validate(payload)


def test_instrument_run_id_read_from_payload():
    event = WorkflowRunStateChange.model_validate(
        {
            "portalRunId": "20260312abcd1234",  # pragma: allowlist secret
            "workflow": {"name": "bssh-to-aws-s3"},
            "payload": {"data": {"inputs": {"instrumentRunId": "231116_A01052"}}},
        }
    )
    assert event.instrument_run_id == "231116_A01052"


def test_instrument_run_id_absent():
    event = WorkflowRunStateChange.model_validate(
        {
            "portalRunId": "20260312abcd1234",  # pragma: allowlist secret
            "workflow": {"name": "x"},
        }
    )
    assert event.instrument_run_id is None


def test_instrument_run_id_in_tags_is_not_used():
    event = WorkflowRunStateChange.model_validate(
        {
            "portalRunId": "20260312abcd1234",  # pragma: allowlist secret
            "workflow": {"name": "bssh-to-aws-s3"},
            "payload": {"data": {"tags": {"instrumentRunId": "231116_A01052"}}},
        }
    )
    assert event.instrument_run_id is None
