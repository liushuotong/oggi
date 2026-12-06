"""Exercise all three API transports over a real Rust TUI and loopback HTTP, without paid keys.

Run from the repository root with MAFFT, the PTY test dependencies and the documented pi-ai
runtime installed. Pass a new output directory for the three sessions and their verification files.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from oggi.agents.llm import pi, settings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    root = args.output.resolve()
    root.mkdir(parents=True, exist_ok=False)
    os.environ["XDG_CONFIG_HOME"] = str(root / "config")
    os.environ["OGGI_AGENT_PROVIDER"] = "api"
    os.environ["no_proxy"] = "localhost,127.0.0.1"
    os.environ["NO_PROXY"] = os.environ["no_proxy"]
    model = pi.model_ids("groq")[0]
    plan = json.dumps({"action": "plan", "steps": [{"tool": "mafft", "args": ["--auto", "toy.fa"],
                       "inputs": ["toy.fa"], "stdout": "aligned.fa"}]})
    seen = []

    class Endpoint(BaseHTTPRequestHandler):
        def log_message(self, *args): pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            is_pi = self.path == "/pi"
            is_claude = self.path == "/v1/messages"
            seen.append((self.path, self.headers.get("Authorization"), self.headers.get("x-api-key"), body["model"]))
            if is_pi:
                assert body["stream"]
                chunk = {"id": "fixture", "object": "chat.completion.chunk", "model": model, "created": 1,
                         "choices": [{"index": 0, "delta": {"role": "assistant", "content": plan}, "finish_reason": None}]}
                final = {**chunk, "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}
                response = ("data: " + json.dumps(chunk) + "\n\ndata: " + json.dumps(final)
                            + "\n\ndata: [DONE]\n\n").encode()
            else:
                response = json.dumps({"content": [{"type": "text", "text": plan}]} if is_claude else
                                      {"choices": [{"message": {"content": plan}}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream" if is_pi else "application/json")
            self.send_header("Content-Length", str(len(response)))
            self.end_headers()
            self.wfile.write(response)

    with ThreadingHTTPServer(("127.0.0.1", 0), Endpoint) as server:
        base = f"http://127.0.0.1:{server.server_port}"
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            for kind, remote_model in [("openai", "custom"), ("anthropic", "claude"), ("pi:groq", model)]:
                key = kind + "-fixture"
                settings.save(base + "/v1" if kind != "pi:groq" else "", remote_model, key, kind)
                env = dict(os.environ)
                if kind == "pi:groq":
                    # Redirect only the documented test provider's fetch. The real pi catalog,
                    # SDK, streaming parser and OGGI adapter are all exercised.
                    hook = root / "loopback.mjs"
                    hook.write_text("const original = globalThis.fetch; globalThis.fetch = (url, options) => {"
                                    "if (new URL(url).hostname !== 'api.groq.com') throw Error('unexpected host');"
                                    "return original(" + json.dumps(base + "/pi") + ", options); };\n")
                    env["NODE_OPTIONS"] = "--import=" + hook.as_uri()
                subprocess.run([sys.executable, str(Path(__file__).with_name("agents_terminal.py")),
                                "--provider", "api", "--workspace", str(root / kind.replace(":", "-"))],
                               env=env, check=True, timeout=300)
                expected = "/pi" if kind == "pi:groq" else "/v1/messages" if kind == "anthropic" else "/v1/chat/completions"
                assert seen.pop() == (expected, None if kind == "anthropic" else "Bearer " + key,
                                      key if kind == "anthropic" else None, remote_model)
                assert not seen
                print(kind, "verified request path, model and credential headers", flush=True)
        finally:
            server.shutdown()
            worker.join()


if __name__ == "__main__":
    main()
