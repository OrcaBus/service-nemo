import json
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = (
    REPO_ROOT
    / "specs/001-nemo-workflow-runner/contracts/NemoRunStateChange.schema.json"
)

WORKFLOW_NAME = "test-workflow"
PORTAL_RUN_ID = "20260312abcd1234"  # pragma: allowlist secret


@pytest.fixture
def contract_schema():
    return json.loads(SCHEMA_PATH.read_text())


@pytest.fixture
def run_env(monkeypatch):
    """Lambda environment with one mapped workflow and synthetic bucket names."""
    monkeypatch.setenv("NEMO_TOOL", "tidydragen")
    monkeypatch.setenv("NEMO_VERSION", "0.0.1-test")
    monkeypatch.setenv("S3_INPUT_BUCKET", "test-input-bucket")
    monkeypatch.setenv("S3_INPUT_PREFIX", "in/prefix/")
    monkeypatch.setenv("S3_OUTPUT_BUCKET", "test-output-bucket")
    monkeypatch.setenv("S3_OUTPUT_PREFIX", "v0.0.1-test")
    monkeypatch.setenv("EVENT_BUS_NAME", "OrcaBusMain")
    monkeypatch.setenv(
        "NEMO_WORKFLOWS",
        json.dumps([WORKFLOW_NAME]),
    )


@pytest.fixture
def sample_wrsc_event():
    """The WorkflowRunStateChange detail as the rule delivers it ($.detail only)."""
    return {
        "id": "wfr-001",
        "version": "1.0.0",
        "timestamp": "2026-03-12T00:00:00Z",
        "orcabusId": "orcabus.workflowrun.001",
        "portalRunId": PORTAL_RUN_ID,
        "workflowRunName": "test-run",
        "workflow": {
            "orcabusId": "orcabus.workflow.001",
            "name": WORKFLOW_NAME,
            "version": "1.0.0",
        },
        "status": "SUCCEEDED",
    }
