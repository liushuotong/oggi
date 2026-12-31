"""Offline, read-only checks for a copied desktop build in a clean environment."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

resources = Path(sys.argv[1]).resolve() / "Contents/Resources"
runtime = resources / "runtime/bin"
assert json.loads((resources/"config.json").read_text()) == {"runtime": "bundled"}
with tempfile.TemporaryDirectory(prefix="oggi clean ") as d:
    home = Path(d)
    env = {"HOME": d, "PATH": f"{runtime}:/usr/bin:/bin:/usr/sbin:/sbin",
           "XDG_CONFIG_HOME": d, "XDG_STATE_HOME": d, "MPLCONFIGDIR": d,
           "LANG": "en_US.UTF-8", "PYTHONNOUSERSITE": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    def run(*args):
        result = subprocess.run(args,cwd=d,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=90)
        if result.returncode:
            raise RuntimeError(f"{args[0]}: {result.stdout.decode(errors='replace')[-1300:]}")
        return result.stdout.decode(errors="replace")
    print(run("oggi","--version").strip(),flush=True)
    catalog = json.loads((resources/"app/build/catalog.json").read_text(encoding="utf-8"))
    def command_names(groups):
        return sorted(t["name"] for g in groups for t in g["tools"] if t["kind"]=="command")
    tools = command_names(json.loads(run("oggi","tools","--json")))
    assert tools and tools == command_names(catalog["groups"])
    assert {"tbtools-plugin", "tbtools-heatmap"}.isdisjoint(tools)
    assert json.loads(run("oggi","research","cycle","list"))["cycles"] == []
    print(len(tools), "desktop and CLI commands agree", flush=True)
    print(run(resources/"oggi-tui","--smoke").strip(),flush=True)
    print(run(runtime/"python3.11","-I","-B","-c",'''
import os,sys,json,sysconfig,ssl,sqlite3,platform
from pathlib import Path
from io import StringIO
import oggi, quickjs, numpy, pandas, scipy, hdbscan, sklearn, networkx, pyhmmer, mcp, json5, jwt, cryptography
from Bio import Phylo
from oggi.synteny.blocks import resolve_backend
from oggi.preprocessing.reduce import find_reduce_rs_engine
from orthofinder_hog import core
import matplotlib
matplotlib.use("Agg")
from matplotlib import pyplot
pyplot.plot([1,2]);pyplot.savefig("check.png")
assert len(Phylo.read(StringIO("((A,B),C);"),"newick").get_terminals()) == 3
assert ssl.create_default_context().get_ca_certs()
assert quickjs.Context().eval("40+2") == 42
assert resolve_backend("rust") == "rust"
assert find_reduce_rs_engine(build=False) is not None
assert all(Path(p).resolve().is_relative_to(Path(sys.prefix).resolve().parent) for p in sys.path)
print("Python",platform.python_version(),"tree, plotting, SSL, QuickJS, native libraries OK")
''').strip(),flush=True)
    for cmd in (["hmmsearch","-h"],["blastp","-version"],["makeblastdb","-version"],
                ["diamond","version"],["mafft","--version"]):
        print(run(*cmd).splitlines()[0],flush=True)
    for tool in ("reduce","cluster","identify","species-tree","subcoli","busco","figure"):
        run("oggi",tool,"--help")
    opts = json.dumps({"workspace":d,"provider":"api"})
    with subprocess.Popen([runtime/"python3.11","-I","-B","-m","oggi.agents.tui_bridge","--startup-config",opts],
                          env=env,cwd=d,stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True) as proc:
        commands = [{"command_type":"refresh_state"},{"command_type":"list_instructions"},
                    {"command_type":"shutdown"}]
        stdout,_ = proc.communicate("".join(json.dumps(c)+"\n" for c in commands),timeout=15)
        events = [json.loads(row)["event_type"] for row in stdout.splitlines()]
        assert proc.returncode == 0 and "state_snapshot" in events and "instruction_files" in events, events
    print("CLI, TUI and desktop bridge OK")
