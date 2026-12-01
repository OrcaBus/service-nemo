import json
from datetime import UTC, datetime

import boto3
import pytest
from moto import mock_aws

from nemo import events
from nemo.models import NemoRunStateChange

NOW = datetime(2026, 3, 12, tzinfo=UTC)


def _detail():
    return NemoRunStateChange(
        portalRunId="20260312abcd1234",  # pragma: allowlist secret
        tool="tidydragen",
        outputId="01HZX3Q8E7K9M2N4P6R8T0V2W4",  # pragma: allowlist secret
        nemoVersion="0.0.1-test",
        workflowName="test-workflow",
        status="SUCCEEDED",
        outputUri="s3://b/p/",
        startedAt=NOW,
        completedAt=NOW,
    )


@pytest.fixture(autouse=True)
def aws_env(monkeypatch):
    monkeypatch.setenv("AWS_DEFAULT_REGION", "ap-southeast-2")
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")  # pragma: allowlist secret
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")  # pragma: allowlist secret
    events._client.cache_clear()
    yield


@mock_aws
def test_emit_run_event_returns_event_id():
    boto3.client("events").create_event_bus(Name="OrcaBusMain")
    try:
        assert events.emit_run_event(_detail())
    finally:
        events._client.cache_clear()


def test_emit_uses_source_detail_type_and_omits_none(monkeypatch):
    sent = {}

    class Client:
        def put_events(self, Entries):
            sent.update(Entries[0])
            return {"FailedEntryCount": 0, "Entries": [{"EventId": "e1"}]}

    monkeypatch.setattr(events, "_client", lambda: Client())
    events.emit_run_event(_detail())
    assert sent["Source"] == "orcabus.nemo"
    assert sent["DetailType"] == "NemoRunStateChange"
    assert "error" not in json.loads(sent["Detail"])


def test_failed_entry_raises(monkeypatch):
    class Client:
        def put_events(self, Entries):
            return {
                "FailedEntryCount": 1,
                "Entries": [{"ErrorCode": "X", "ErrorMessage": "nope"}],
            }

    monkeypatch.setattr(events, "_client", lambda: Client())
    with pytest.raises(RuntimeError, match="nope"):
        events.emit_run_event(_detail())


def test_truncate_error():
    assert len(events.truncate_error("x" * 5000)) == 1000
