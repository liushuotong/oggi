"""Opt-in real TUI check. Requires pexpect, pyte, MAFFT, Cargo or a cached TUI."""
import argparse
import json
import os
from pathlib import Path
import sys
import time

import pexpect
import pyte


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--provider", choices=("chatgpt", "codex", "api"), required=True)
    cli.add_argument("--workspace", type=Path, required=True, help="must be a new directory")
    cli.add_argument("--new-login", action="store_true", help="open a fresh OGGI account picker")
    args = cli.parse_args()
    root = args.workspace.resolve()
    root.mkdir(parents=True, exist_ok=False)
    sequences = {"toy1": "ACDEFGHIKLMNPQRS", "toy2": "ACDFGHIKLMNPQRS", "toy3": "ACDEFGHIKLMNQRS"}
    (root / "toy.fa").write_text("".join(f">{k}\n{v}\n" for k, v in sequences.items()))
    env = dict(os.environ, TERM="xterm-256color", PYTHONDONTWRITEBYTECODE="1")
    child = pexpect.spawn(sys.executable, ["-B", "-m", "oggi", "agents", "--provider", args.provider,
                          "--workspace", str(root)], env=env, encoding="utf-8", dimensions=(58, 185))
    screen = pyte.Screen(185, 58)
    stream = pyte.Stream(screen)
    milestones = []

    def visible_lines():
        # Partial terminal redraws can leave an empty continuation cell from a
        # double-width character. It takes no extra space in the joined text.
        return ["".join(screen.buffer[y][x].data for x in range(screen.columns))
                for y in range(screen.lines)]

    def mark(name):
        milestones.append(name)
        print(name, flush=True)

    def wait(label, predicate, seconds=30):
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            try:
                stream.feed(child.read_nonblocking(65536, timeout=.25))
            except pexpect.TIMEOUT:
                pass
            contents = " ".join(" ".join(line.replace("│", " ") for line in visible_lines()).split())
            if predicate(contents):
                mark(label)
                return
            if "Error:" in contents:
                # Terminal output can include identity or authorization URLs. Print only the error.
                err = contents.split("Error:")[-1].split("▌")[0].strip()
                raise RuntimeError(f"{label}: {err[:230]}")
        raise TimeoutError(label)

    def send(text):
        child.send(text + "\r")

    def replied(command, answer):
        def check(contents):
            # The terminal marks user turns with › and leaves replies unprefixed.
            # Exclude the composer and footer, which also show a › prompt.
            lines = visible_lines()[:-5]
            turns = [i for i, line in enumerate(lines) if line.lstrip().startswith("› ")]
            return (bool(turns) and lines[turns[-1]].strip() == "› " + command
                    and answer in " ".join(" ".join(lines[turns[-1] + 1:]).split()))
        return check

    try:
        wait("terminal opened", lambda s: "workspace:" in s and "Ctrl+P menu" in s)
        if args.provider != "api":
            send("/login codex" if args.provider == "codex" else "/login new" if args.new_login else "/login")
            if args.provider == "chatgpt":
                wait("browser login opened or existing authorization selected",
                     lambda s: any(t in s for t in ("Continue with ChatGPT in the browser", "selected.", "connected.")))
            wait("ChatGPT login confirmed", lambda s: any(t in s for t in (
                "ChatGPT plan usage enabled", "selected. Use /login again", "Codex ChatGPT login confirmed")), 305)
        else:
            send("/provider api")
            wait("original API provider selected", lambda s: "Provider: api" in s)
        send("用 MAFFT 的 --auto 对 toy.fa 中三条人工蛋白序列做多序列比对。请起草一个步骤，将标准输出保存到 aligned.fa，并将 toy.fa 声明为输入。先等待我确认。")
        wait("natural-language draft", lambda s: "Proceed with this plan?" in s and "aligned.fa" in s, 240)
        assert not (root / "aligned.fa").exists() and not (root / ".oggi").exists()
        send("/plan")
        wait("reviewed command", replied("/plan", "mafft --auto toy.fa > aligned.fa"))
        send("/check")
        wait("preflight ready", lambda s: "Plan check: ready" in s)
        send("/run")
        wait("run completed", lambda s: "completed" in s and (root / "aligned.fa").is_file(), 60)
        send("/results")
        wait("viewed results", replied("/results", "mafft completed"))
        send("/results aligned.fa")
        wait("read alignment from results", replied("/results aligned.fa", ">toy3"))
        send("/quit")
        child.expect(pexpect.EOF, timeout=10)
        child.close()
        assert child.exitstatus == 0
        manifests = list(root.glob(".oggi/agent-runs/run-*/run.json"))
        assert len(manifests) == 1
        record = json.loads(manifests[0].read_text())
        step, = record["steps"]
        assert record["status"] == step["status"] == "completed" and step["returncode"] == 0
        assert step["tool"] == "mafft" and step["stdout"] == "aligned.fa"
        assert (manifests[0].parent / step["log"]).is_file()
        found = {}
        for line in (root/"aligned.fa").read_text().splitlines():
            if line.startswith(">"):
                name = line[1:]
                found[name] = ""
            else:
                found[name] += line
        assert {k: v.replace("-", "").upper() for k,v in found.items()} == sequences
        lengths = {len(v) for v in found.values()}
        assert len(lengths) == 1
        summary = {"provider": args.provider, "terminal": "Rust TUI over PTY", "milestones": milestones,
                   "sequences": len(found), "alignment_columns": lengths.pop(), "status": record["status"],
                   "manifest": str(manifests[0].relative_to(root)), "exit_code": child.exitstatus}
        (root/"verification.json").write_text(json.dumps(summary, indent=2)+"\n")
        print(json.dumps(summary), flush=True)
    finally:
        if child.isalive():
            child.sendcontrol("c")
            child.close(force=True)


if __name__ == "__main__":
    main()
