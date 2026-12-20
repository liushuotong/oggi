"""An opt-in shared-filesystem Slurm runner. Only local trusted config defines commands."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from .engine import encode, require


def command(argv):
    return subprocess.run(
        argv, check=True, text=True, capture_output=True, timeout=30
    ).stdout.strip()


def poll(job):
    try:
        active = command(["squeue", "-h", "-j", job, "-o", "%T"])
    except subprocess.CalledProcessError:
        active = ""  # Some installations return an error once a job leaves squeue.
    if active:
        return active.splitlines()[0]
    data = command(["sacct", "-X", "-nP", "-j", job, "--format=JobIDRaw,State,ExitCode"])
    for line in data.splitlines():
        parts = line.split("|")
        if len(parts) >= 3 and parts[0] == job:
            state = parts[1].split()[0].rstrip("+")
            if state == "COMPLETED":
                require(parts[2] == "0:0", "Nonzero Slurm exit")
            return state
    return "ACCOUNTING_PENDING"


def run(packet, path):
    cfg = json.loads(path.read_text())
    script = (path.parent / cfg["script"]).resolve(strict=True)
    root = (path.parent / cfg["shared"]).resolve(strict=True)
    rid = packet["run_id"]
    require(len(rid) == 32 and all(c in "0123456789abcdef" for c in rid), "Invalid run ID")
    # Same logical step on a retry must reconcile its existing job before resubmitting.
    directory = root / rid / str(len(packet["history"]))
    directory.mkdir(parents=True, mode=0o700, exist_ok=True)
    request = directory / "input.json"
    result = directory / "output.json"
    receipt = directory / "job.txt"
    stable = {k: v for k, v in packet.items() if k not in ("version", "attempts")}
    body = encode(stable)
    if not request.exists():
        with request.open("x") as file:
            file.write(body)
            file.flush()
            os.fsync(file.fileno())
        job = command(
            [
                "sbatch",
                "--parsable",
                "--job-name=alt-" + rid[:12] + "-" + directory.name,
                "--chdir=" + str(directory),
                "--output=" + str(directory / "slurm-%j.log"),
                str(script),
                str(request),
                str(result),
            ]
        ).split(";")[0]
        require(job.isdigit(), "No numeric Slurm receipt")
        receipt.write_text(job)
    require(
        request.read_text() == body and receipt.is_file(),
        "Uncertain submission: reconcile job manually",
    )
    job = receipt.read_text().strip()
    require(job.isdigit(), "Invalid job receipt")
    deadline = time.monotonic() + cfg.get("timeout", 3600)
    while time.monotonic() < deadline:
        state = poll(job)
        (directory / "status.json").write_text(
            encode({"job_id": job, "state": state, "checked": time.time()})
        )
        if state == "COMPLETED":
            require(
                result.is_file() and result.stat().st_size <= 262144,
                "Missing or oversized Slurm output",
            )
            reply = json.loads(result.read_text())
            require(isinstance(reply.get("result"), dict), "Missing job result")
            reply["result"]["slurm_job_id"] = job
            return reply
        require(
            state
            in (
                "PENDING",
                "RUNNING",
                "COMPLETING",
                "CONFIGURING",
                "SUSPENDED",
                "REQUEUED",
                "ACCOUNTING_PENDING",
                "RESIZING",
                "STAGE_OUT",
            ),
            "Slurm terminal failure: " + state,
        )
        time.sleep(max(2, cfg.get("poll", 20)))
    raise TimeoutError("Slurm job may still be active. Check recorded job ID.")


if __name__ == "__main__":
    print(encode(run(json.load(sys.stdin), Path(sys.argv[1]).resolve())))
