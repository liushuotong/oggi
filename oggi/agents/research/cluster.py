"""One remote management session per small JSON job. The batch script runs on Slurm."""

import base64
import json
import shlex
import subprocess
import sys
from pathlib import Path

from .engine import encode, require


def payload(data):
    return base64.b64encode(data).decode("ascii")


def script_for(packet, path):
    cfg = json.loads(path.read_text())
    rid = packet["run_id"]
    require(len(rid) == 32 and all(c in "0123456789abcdef" for c in rid), "Invalid run ID")
    root = Path(cfg["root"])
    require(root.is_absolute(), "Shared root must be absolute")
    directory = str(root / rid / str(len(packet["history"])))
    body = encode({k: v for k, v in packet.items() if k not in ("version", "attempts")}).encode()
    batch = (path.parent / cfg["script"]).read_bytes()
    require(len(body) + len(batch) <= 56000, "Use shared input paths for large jobs")
    # This transport is for nonsensitive synthetic input only. argv is visible to local processes.
    return f"""set -eu
umask 077
dir={shlex.quote(directory)}
mkdir -p "$dir"
cd "$dir"
printf %s {payload(body)} | base64 -d > "request.$$"
printf %s {payload(batch)} | base64 -d > "script.$$"
trap 'rm -f "request.$$" "script.$$"' EXIT
if mkdir submitted 2>/dev/null; then
  cp "request.$$" input.json
  cp "script.$$" task.sh
  id=$(sbatch --parsable --job-name=alt-{rid[:10]} --output=job-%j.log task.sh "$dir/input.json" "$dir/output.json")
  id=${{id%%;*}}
  printf '%s\\n' "$id" > job.id
else
  cmp -s "request.$$" input.json && cmp -s "script.$$" task.sh || exit 42
  test -s job.id || exit 43
  id=$(cat job.id)
fi
case "$id" in ''|*[!0-9]*) exit 44;; esac
echo "ALT_JOB=$id"
while squeue -h -j "$id" -o '%T' 2>/dev/null | grep -q .; do sleep 5; done
for i in {{1..12}}; do
  rec=$(sacct -X -nP -j "$id" -o JobIDRaw,State,ExitCode,NodeList,AllocCPUS,Elapsed,ReqMem | awk -F'|' -v j="$id" '$1==j')
  case "$rec" in
    *'|COMPLETED|0:0|'*) break;;
    *'|FAILED|'*|*'|CANCELLED'*|*'|TIMEOUT|'*|*'|OUT_OF_MEMORY|'*) echo "ALT_STATE=$rec"; exit 45;;
  esac
  sleep 3
done
echo "ALT_STATE=$rec"
case "$rec" in *'|COMPLETED|0:0|'*) ;; *) exit 46;; esac
test -s output.json
test "$(wc -c <output.json)" -le 250000
echo "ALT_RESULT=$(base64 -w0 output.json)"
"""


def run(packet, path):
    cfg = json.loads(path.read_text())
    cmd = cfg["launcher"]
    require(
        isinstance(cmd, list) and cmd and all(isinstance(x, str) for x in cmd),
        "Operator launcher required",
    )
    proc = subprocess.run(
        [*cmd, "bash -lc " + shlex.quote(script_for(packet, path))],
        text=True,
        capture_output=True,
        timeout=cfg.get("timeout", 600),
    )
    data = dict(
        line.split("=", 1)
        for line in proc.stdout.splitlines()
        if line.startswith(("ALT_JOB=", "ALT_STATE=", "ALT_RESULT="))
    )
    job = data.get("ALT_JOB", "")
    require(
        job.isdigit() and not proc.returncode,
        "Reconcile scheduler submission " + (job if job.isdigit() else "without receipt"),
    )
    status = data["ALT_STATE"].split("|")
    require(
        status[:3] == [job, "COMPLETED", "0:0"] and not status[3].startswith("login"),
        "Scheduler verification failed",
    )
    reply = json.loads(base64.b64decode(data["ALT_RESULT"], validate=True))
    reply["result"]["scheduler"] = dict(
        zip(("job", "state", "exit", "node", "cores", "elapsed", "memory"), status)
    )
    return reply


if __name__ == "__main__":
    print(encode(run(json.load(sys.stdin), Path(sys.argv[1]).resolve())))
