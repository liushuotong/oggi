"""Validate a staged offline Electron application without accessing user state."""
import json
from pathlib import Path
import subprocess
import sys

root=Path(sys.argv[1]).resolve()
if (root/"Contents").is_dir():
    assert (root/"Contents/MacOS/oggi-computer-use").is_file()
    root=root/"Contents/Resources"
    for name in ("LICENSE.deepseek","LICENSE.cua-driver"):
        assert (root/"Licenses"/name).is_file()
    site=root
elif (root/"oggi-desktop.exe").is_file():
    site=root/"runtime/Lib/site-packages"
    root=root/"resources"
else:
    site=root/"runtime/lib/python3.11/site-packages"
    root=root/"desktop/resources"
app=root/"app"
for file in ("index.html","main.cjs","preload.cjs","services/chat-state.cjs","services/computer-use.cjs","services/computer-browser.cjs","services/computer-dom.cjs","build/ui.js","build/ui.css","build/catalog.json"):
    assert (app/file).stat().st_size>0,file
for file in ("main.cjs","preload.cjs","services/chat-state.cjs","services/computer-use.cjs","services/computer-browser.cjs","services/computer-dom.cjs","build/ui.js"):
    subprocess.run(["node","--check",str(app/file)],check=True)
assert json.loads((app/"package.json").read_text())["main"]=="main.cjs"
assert not (site/"oggi/desktop/app.py").exists()
assert (site/"oggi/agents/tui_bridge.py").is_file()
assert (site/"oggi/agents/agents/chat_input.py").is_file()
assert (site/"oggi/agents/tools/computer_use.py").is_file()
assert (site/"oggi/agents/research/pipeline.py").is_file()
assert (site/"oggi/agents/llm/policy.py").is_file()
for name in ("store.py", "permissions.py", "text.py", "goals.py", "changes.py", "verification.py", "desktop.py"):
    assert (site/"oggi/agents/runtime"/name).is_file(), name
assert (site/"oggi/desktop/extras.py").is_file()
assert (site/"oggi/agents/entrypoints/study.py").is_file()
for adapter in ("PluginHost.java", "tbtools_plugins.py", "tbtools.py"):
    assert not (site/"oggi/plugins"/adapter).exists(), adapter
print("Electron frontend and local bridge verified")
