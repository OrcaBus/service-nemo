import os
import subprocess
from datetime import date
from pathlib import Path

import pytest

from nemo import runner
from nemo.config import RunConfig
from nemo.runner import RunnerError, build_uris, run_nemo

CONFIG = RunConfig(
    tool="tidydragen",
    nemoVersion="0.0.1-test",
    outputBucket="out-bucket",
    outputPrefix="v0.0.1-test",
    inputBucket="in-bucket",
    workflows={"wf-a": "in/prefix/wf-a", "bssh-to-aws-s3": "root/primary"},
)
RUN_ID = "01HZX3Q8E7K9M2N4P6R8T0V2W4"  # pragma: allowlist secret


def _arg(cmd, flag):
    return cmd[cmd.index(flag) + 1]


class FakeSubprocess:
    """Stands in for subprocess.run; writes files like nemo would."""

    def __init__(
        self, write_input=True, write_output=True, fail_step=None, timeout_step=None
    ):
        self.calls = []
        self.write_input = write_input
        self.write_output = write_output
        self.fail_step = fail_step
        self.timeout_step = timeout_step

    def __call__(self, cmd, **kwargs):
        self.calls.append((cmd, kwargs))
        step = " ".join(cmd[:2])
        if step == self.timeout_step:
            raise subprocess.TimeoutExpired(cmd, kwargs["timeout"])
        if step == self.fail_step:
            raise subprocess.CalledProcessError(2, cmd, stderr="boom /secret/path")
        if cmd[1] == "s3sync" and self.write_input:
            Path(_arg(cmd, "--dest"), "sample.tsv").write_text("x")
        if cmd[1] == "tidy" and self.write_output:
            Path(_arg(cmd, "--output_dir"), "out.parquet").write_text("x")
        return subprocess.CompletedProcess(cmd, 0, "", "")


def _run(fake, monkeypatch, tmp_path, remaining_ms=lambda: 900_000):
    monkeypatch.setattr(runner.subprocess, "run", fake)
    return run_nemo(
        portal_run_id="20260312abcd1234",  # pragma: allowlist secret
        output_id=RUN_ID,
        workflow_name="wf-a",
        config=CONFIG,
        remaining_ms=remaining_ms,
        tmp_root=str(tmp_path),
    )


def test_commands_and_arguments(monkeypatch, tmp_path):
    fake = FakeSubprocess()
    result = _run(fake, monkeypatch, tmp_path)

    sync, tidy, upload = (c for c, _ in fake.calls)
    assert sync[:2] == ["tidydragen.R", "s3sync"]
    assert "--workflow" not in sync
    assert _arg(sync, "--src") == "s3://in-bucket/in/prefix/wf-a/20260312abcd1234/"

    assert tidy[:2] == ["tidydragen.R", "tidy"]
    assert "--workflow" not in tidy
    assert _arg(tidy, "--input_id") == "20260312abcd1234"
    assert _arg(tidy, "--output_id") == RUN_ID
    assert _arg(tidy, "--format") == "parquet"
    assert "--prefix_include" in tidy

    assert upload[:3] == ["aws", "s3", "sync"]
    day = result.started_at.date().isoformat()
    expected = f"s3://out-bucket/v0.0.1-test/output_date={day}/portal_run_id=20260312abcd1234/output_id={RUN_ID}/"
    assert upload[4] == expected
    assert "--delete" not in upload
    assert result.output_uri == expected
    assert result.output_id == RUN_ID


def test_timeouts_are_below_remaining_lambda_time(monkeypatch, tmp_path):
    fake = FakeSubprocess()
    _run(fake, monkeypatch, tmp_path, remaining_ms=lambda: 300_000)
    expected = 300 - runner.SAFETY_MARGIN_SECONDS
    assert all(kw["timeout"] == expected for _, kw in fake.calls)


def test_no_time_left_fails_before_running(monkeypatch, tmp_path):
    fake = FakeSubprocess()
    with pytest.raises(RunnerError, match="timed out"):
        _run(fake, monkeypatch, tmp_path, remaining_ms=lambda: 30_000)
    assert fake.calls == []


@pytest.mark.parametrize("step", ["tidydragen.R s3sync", "tidydragen.R tidy", "aws s3"])
def test_nonzero_exit_raises_short_summary(monkeypatch, tmp_path, step):
    with pytest.raises(RunnerError) as exc_info:
        _run(FakeSubprocess(fail_step=step), monkeypatch, tmp_path)
    assert "exit code 2" in str(exc_info.value)
    assert "/secret/path" not in str(exc_info.value)


def test_subprocess_timeout_is_reported(monkeypatch, tmp_path):
    with pytest.raises(RunnerError, match="tidydragen tidy timed out"):
        _run(FakeSubprocess(timeout_step="tidydragen.R tidy"), monkeypatch, tmp_path)


def test_empty_input_fails(monkeypatch, tmp_path):
    fake = FakeSubprocess(write_input=False)
    with pytest.raises(RunnerError, match="no parsable input files"):
        _run(fake, monkeypatch, tmp_path)
    assert len(fake.calls) == 1  # tidy and upload never ran


def test_no_output_is_not_uploaded(monkeypatch, tmp_path):
    fake = FakeSubprocess(write_output=False)
    with pytest.raises(RunnerError, match="no output files"):
        _run(fake, monkeypatch, tmp_path)
    assert all(c[0] != "aws" for c, _ in fake.calls)


def test_upload_failure_fails_run(monkeypatch, tmp_path):
    with pytest.raises(RunnerError, match="output upload failed"):
        _run(FakeSubprocess(fail_step="aws s3"), monkeypatch, tmp_path)


def test_out_of_space_propagates(monkeypatch, tmp_path):
    def full_disk(cmd, **kwargs):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(runner.subprocess, "run", full_disk)
    with pytest.raises(OSError):
        run_nemo(
            portal_run_id="r1",
            output_id=RUN_ID,
            workflow_name="wf-a",
            config=CONFIG,
            remaining_ms=lambda: 900_000,
            tmp_root=str(tmp_path),
        )


def test_temp_directory_is_removed(monkeypatch, tmp_path):
    _run(FakeSubprocess(), monkeypatch, tmp_path)
    assert os.listdir(tmp_path) == []


def test_each_run_gets_its_own_output_folder():
    day = date(2026, 2, 9)
    in_a, out_a = build_uris("run-a", "wf-a", "01AAAAAAAAAAAAAAAAAAAAAAAA", CONFIG, day)
    in_b, out_b = build_uris("run-a", "wf-a", "01BBBBBBBBBBBBBBBBBBBBBBBB", CONFIG, day)
    assert in_a == in_b == "s3://in-bucket/in/prefix/wf-a/run-a/"
    assert out_a != out_b


def test_output_uses_hive_style_date_run_and_id_partitions():
    _, out = build_uris(
        "run-a", "wf-a", "01AAAAAAAAAAAAAAAAAAAAAAAA", CONFIG, date(2026, 2, 9)
    )
    assert out == (
        "s3://out-bucket/v0.0.1-test/output_date=2026-02-09/"
        "portal_run_id=run-a/output_id=01AAAAAAAAAAAAAAAAAAAAAAAA/"
    )


@pytest.mark.parametrize("bad", ["", "a/b", "..", "x..y"])
def test_unsafe_portal_run_id_rejected(bad):
    with pytest.raises(RunnerError):
        build_uris(bad, "wf-a", RUN_ID, CONFIG, date(2026, 2, 9))


def test_bssh_input_uses_instrument_run_id_portal_run_id_and_reports_folder():
    input_uri, _ = build_uris(
        "run-a", "bssh-to-aws-s3", RUN_ID, CONFIG, date(2026, 2, 9), "231116_A01052"
    )
    assert input_uri == "s3://in-bucket/root/primary/231116_A01052/run-a/Reports/"


@pytest.mark.parametrize("bad", [None, "", "a/b", ".."])
def test_bssh_requires_safe_instrument_run_id(bad):
    with pytest.raises(RunnerError):
        build_uris("run-a", "bssh-to-aws-s3", RUN_ID, CONFIG, date(2026, 2, 9), bad)


def test_unconfigured_workflow_rejected():
    with pytest.raises(RunnerError):
        build_uris("run-a", "other", RUN_ID, CONFIG, date(2026, 2, 9))
