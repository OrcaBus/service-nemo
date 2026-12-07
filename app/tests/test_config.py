import json

import pytest

from nemo.config import ConfigError, load_config


def test_loads_config_and_normalises_prefixes(run_env):
    config = load_config()
    assert config.nemoVersion == "0.0.1-test"
    assert config.inputBucket == "test-input-bucket"
    assert config.workflows == {"test-workflow": "in/prefix"}
    assert config.outputPrefix == "v0.0.1-test"


@pytest.mark.parametrize("value", ["", "/", " "])
def test_empty_output_prefix_fails(run_env, monkeypatch, value):
    monkeypatch.setenv("S3_OUTPUT_PREFIX", value)
    with pytest.raises(ConfigError):
        load_config()


@pytest.mark.parametrize("value", ["", "   "])
def test_empty_nemo_version_fails(run_env, monkeypatch, value):
    monkeypatch.setenv("NEMO_VERSION", value)
    with pytest.raises(ConfigError, match="NEMO_VERSION"):
        load_config()


def test_missing_version_fails(run_env, monkeypatch):
    monkeypatch.delenv("NEMO_VERSION")
    with pytest.raises(ConfigError, match="NEMO_VERSION"):
        load_config()


@pytest.mark.parametrize("prefix", ["", "/"])
def test_empty_workflow_prefix_fails(run_env, monkeypatch, prefix):
    monkeypatch.setenv("NEMO_WORKFLOWS", json.dumps({"w": prefix}))
    with pytest.raises(ConfigError):
        load_config()


def test_workflows_must_be_a_non_empty_map(run_env, monkeypatch):
    for value in ("{}", "[]", '["w"]', '{"w": {}}'):
        monkeypatch.setenv("NEMO_WORKFLOWS", value)
        with pytest.raises(ConfigError):
            load_config()


def test_invalid_workflows_json_fails(run_env, monkeypatch):
    monkeypatch.setenv("NEMO_WORKFLOWS", "{not json")
    with pytest.raises(ConfigError, match="NEMO_WORKFLOWS"):
        load_config()


def test_missing_tool_fails(run_env, monkeypatch):
    monkeypatch.delenv("NEMO_TOOL")
    with pytest.raises(ConfigError, match="NEMO_TOOL"):
        load_config()


def test_unknown_tool_fails(run_env, monkeypatch):
    monkeypatch.setenv("NEMO_TOOL", "othertool")
    with pytest.raises(ConfigError):
        load_config()
