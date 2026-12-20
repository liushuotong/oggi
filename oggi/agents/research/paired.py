"""Run a registered measurement program per arm in independent working directories.

Only the operator supplies argv. The analysis child sees one arm, one split and
its unit IDs. Other arms' measurements and validation outcomes are omitted.
"""

import json
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from .discovery import mapping
from .engine import encode, require
from .ledger import number


def measure(packet, manifest):
    spec = json.loads(manifest.read_text(encoding="utf8"))
    stage = packet["stage"]
    require(
        stage in ("pilot", "experiment", "ablation", "validate", "audit"), "Not a measurement stage"
    )
    artifacts = packet["artifacts"]
    history = {x["stage"]: artifacts[x["id"]] for x in packet["history"]}
    protocol = history["protocol"]
    require(
        protocol["baseline"] == spec["baseline"]
        and protocol["metric"] == spec["metric"]
        and protocol["direction"] == spec["direction"],
        "Incompatible measurement protocol",
    )
    split = {"validate": "validation", "pilot": "pilot"}.get(stage, "development")
    units = protocol["splits"][split]
    winner = packet.get("winner")
    if stage == "ablation":
        arms = [winner, *spec["ablate"][winner]]
    elif stage == "validate":
        arms = [protocol["baseline"], winner]
    elif stage == "audit":
        arms = list(history["experiment"]["scores"])
    else:
        arms = [protocol["baseline"], *packet["arms"]]
    require(set(arms) <= set(spec["arms"]), "Unregistered measurement arm")
    output = {}
    provenance = {}
    charges = []
    for arm in arms:
        argv = spec["arms"][arm]
        require(
            isinstance(argv, list) and argv and all(isinstance(x, str) for x in argv),
            "Invalid operator command",
        )
        command = [
            x.replace("{root}", str(manifest.parent)).replace("{python}", sys.executable)
            for x in argv
        ]
        request = {"arm": arm, "split": split, "units": units, "metric": spec["metric"]}
        with TemporaryDirectory(prefix="oggi.agents.research-measure-") as folder:
            proc = subprocess.run(
                command,
                cwd=folder,
                check=True,
                input=encode(request),
                text=True,
                capture_output=True,
                timeout=spec.get("timeout", 120),
            )
        measurement = json.loads(proc.stdout)
        require(measurement.get("provenance"), "Missing measurement provenance")
        if "cost_usd" in measurement:
            require(number(measurement["cost_usd"]), "Invalid arm cost")
            charges.append(measurement["cost_usd"])
        output[arm] = measurement["scores"]
        provenance[arm] = measurement["provenance"]
    mapping(output, units, arms)
    usage = {"cost_usd": sum(charges)} if len(charges) == len(arms) else {}
    if stage == "audit":
        # Independent attestation carries the operator's checks, never inferred from a successful process.
        checks = json.loads((manifest.parent / spec["attestation"]).read_text(encoding="utf8"))
        require(
            checks["run_id"] == packet["run_id"]
            and checks["frozen"] == packet["frozen"]
            and checks["draft_id"]
            == next(h["id"] for h in reversed(packet["history"]) if h["stage"] == "draft"),
            "Audit attestation mismatch",
        )
        return {
            "result": dict(checks, replay_scores=output, replay_provenance=provenance),
            "usage": usage,
        }
    result = dict(scores=output, provenance=provenance)
    if stage == "ablation":
        result["components"] = spec["ablate"][winner]
    if stage == "validate":
        result["limitations"] = spec["limitations"]
    return {"result": result, "usage": usage}


if __name__ == "__main__":
    print(encode(measure(json.load(sys.stdin), Path(sys.argv[1]).resolve())))
