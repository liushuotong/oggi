"""Minimal measurement executable. Receives no past results or other arm data."""

import json
import sys

from comparison import PROVENANCE, score

request = json.load(sys.stdin)
arm = request["arm"]
if arm.startswith("remove-"):
    arm = arm.removeprefix("remove-")
values = {key: score(arm, key) for key in request["units"]}
print(json.dumps({"cost_usd": 0, "scores": values, "provenance": PROVENANCE}))
