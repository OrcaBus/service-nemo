"""Run a tidy tool (tidydragen or tidywigits) for one workflow run: s3sync inputs, tidy, upload outputs."""

from __future__ import annotations

import json
import logging
import os
import subprocess
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from ulid import ULID

from nemo.config import RunConfig

logger = logging.getLogger(__name__)
# The Lambda root logger defaults to WARNING, which would hide the INFO logs below
logger.setLevel(logging.INFO)

# bssh-to-aws-s3 inputs sit deeper: <workflow prefix>/<instrumentRunId>/<portalRunId>/Reports/
BSSH_WORKFLOW_NAME = "bssh-to-aws-s3"
BSSH_INPUT_SUBFOLDER = "Reports"

# Time kept free before the Lambda limit so the handler can still emit its failure event.
SAFETY_MARGIN_SECONDS = 60


def _log(message: str, level: int = logging.INFO, **fields: Any) -> None:
    """One JSON log line, the same format as the handler, so logs can be filtered by field."""
    logger.log(level, json.dumps({"message": message, **fields}, default=str))


class RunnerError(RuntimeError):
    """A nemo run failed. The message is a short summary safe to put in an event."""


@dataclass(frozen=True)
class RunResult:
    output_id: str
    input_uri: str
    output_uri: str
    started_at: datetime
    completed_at: datetime


def new_output_id() -> str:
    """Output ID, generated before nemo is launched."""
    return str(ULID())


def build_uris(
    portal_run_id: str,
    workflow_name: str,
    output_id: str,
    config: RunConfig,
    output_date: date,
    instrument_run_id: str | None = None,
) -> tuple[str, str]:
    """
    Input and output folders for one run, built only from config, the run IDs and the run date.

    Input:  s3://<bucket>/<workflow prefix>/<portalRunId>/
            bssh-to-aws-s3 only: s3://<bucket>/<workflow prefix>/<instrumentRunId>/<portalRunId>/Reports/
    Output: s3://<bucket>/<outputPrefix>/output_date=<YYYY-MM-DD>/portal_run_id=<portalRunId>/output_id=<outputId>/
    The output uses Hive-style partitions, so Athena and DuckDB can filter on all three columns.
    """
    if not portal_run_id or "/" in portal_run_id or ".." in portal_run_id:
        raise RunnerError("invalid portal run id")
    prefix = config.workflows.get(workflow_name)
    if prefix is None:
        raise RunnerError("workflow is not configured for this tool")
    folder = f"{prefix}/{portal_run_id}"
    if workflow_name == BSSH_WORKFLOW_NAME:
        if (
            not instrument_run_id
            or "/" in instrument_run_id
            or ".." in instrument_run_id
        ):
            raise RunnerError("missing or invalid instrument run id")
        folder = f"{prefix}/{instrument_run_id}/{portal_run_id}/{BSSH_INPUT_SUBFOLDER}"
    input_uri = f"s3://{config.inputBucket}/{folder}/"
    output_uri = (
        f"s3://{config.outputBucket}/{config.outputPrefix}"
        f"/output_date={output_date.isoformat()}"
        f"/portal_run_id={portal_run_id}/output_id={output_id}/"
    )
    return input_uri, output_uri


def _run(step: str, cmd: list[str], remaining_ms: Callable[[], int]) -> None:
    timeout = remaining_ms() / 1000 - SAFETY_MARGIN_SECONDS
    if timeout <= 0:
        _log("step skipped, not enough time left", logging.ERROR, step=step)
        raise RunnerError(f"{step} timed out: not enough time left")
    # The command carries the S3 URIs, so a failed step can be reproduced from the logs
    _log("step started", step=step, command=cmd, timeoutSeconds=round(timeout))
    start = time.monotonic()
    try:
        subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        _log("step timed out", logging.ERROR, step=step, command=cmd)
        raise RunnerError(f"{step} timed out") from exc
    except subprocess.CalledProcessError as exc:
        # The event summary stays short and free of input paths. Full detail is in the logs.
        _log(
            "step failed",
            logging.ERROR,
            step=step,
            exitCode=exc.returncode,
            command=cmd,
            stderrTail=(exc.stderr or "")[-2000:],
        )
        raise RunnerError(f"{step} failed with exit code {exc.returncode}") from exc
    _log("step finished", step=step, seconds=round(time.monotonic() - start, 1))


def _has_files(path: str) -> bool:
    return any(files for _, _, files in os.walk(path))


def run_nemo(
    *,
    portal_run_id: str,
    output_id: str,
    workflow_name: str,
    config: RunConfig,
    remaining_ms: Callable[[], int],
    tmp_root: str = "/tmp",
    instrument_run_id: str | None = None,
) -> RunResult:
    """
    Sync inputs from S3, run `<tool>.R tidy`, and upload to a new output folder named by the
    run date and output ID. Earlier outputs are never touched.

    Raises:
        RunnerError: any step failed, timed out, or found no files.
    """
    executable = f"{config.tool}.R"
    started_at = datetime.now(tz=UTC)
    input_uri, output_uri = build_uris(
        portal_run_id,
        workflow_name,
        output_id,
        config,
        started_at.date(),
        instrument_run_id,
    )

    _log(
        "nemo run started",
        portalRunId=portal_run_id,
        workflow=workflow_name,
        tool=config.tool,
        outputId=output_id,
        inputUri=input_uri,
        outputUri=output_uri,
    )

    with tempfile.TemporaryDirectory(dir=tmp_root) as tmp:
        in_dir = os.path.join(tmp, "input")
        out_dir = os.path.join(tmp, "output")
        os.makedirs(in_dir)
        os.makedirs(out_dir)

        _run(
            f"{config.tool} s3sync",
            [
                executable,
                "s3sync",
                "--src",
                input_uri,
                "--dest",
                in_dir,
            ],
            remaining_ms,
        )
        if not _has_files(in_dir):
            _log("no input files after sync", logging.ERROR, inputUri=input_uri)
            raise RunnerError("no parsable input files found")

        _run(
            f"{config.tool} tidy",
            [
                executable,
                "tidy",
                "--input_dir",
                in_dir,
                "--output_dir",
                out_dir,
                "--input_id",
                portal_run_id,
                "--output_id",
                output_id,
                "--prefix_include",
                "--format",
                "parquet",
            ],
            remaining_ms,
        )
        if not _has_files(out_dir):
            _log("nemo produced no output files", logging.ERROR, inputUri=input_uri)
            raise RunnerError("nemo produced no output files")

        # The output folder is new for every run, so nothing is deleted or overwritten
        _run(
            "output upload",
            ["aws", "s3", "sync", out_dir, output_uri],
            remaining_ms,
        )

    completed_at = datetime.now(tz=UTC)
    _log(
        "nemo run finished",
        outputId=output_id,
        outputUri=output_uri,
        seconds=round((completed_at - started_at).total_seconds(), 1),
    )
    return RunResult(
        output_id=output_id,
        input_uri=input_uri,
        output_uri=output_uri,
        started_at=started_at,
        completed_at=completed_at,
    )
