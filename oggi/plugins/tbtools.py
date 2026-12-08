"""Render a matrix with the local TBtools-II graphics service."""
import json
import os
from pathlib import Path
from urllib.request import ProxyHandler, Request, build_opener


def add_parser(sp):
    parser = sp.add_parser("tbtools-heatmap", help="render a labeled tab-delimited matrix using local TBtools-II")
    parser.add_argument("--matrix", required=True)
    parser.add_argument("-o", "--output", help="default: MATRIX_STEM.tbtools-heatmap.pdf; PNG and SVG are also supported")
    parser.set_defaults(func=render)
    return parser


def render(args):
    matrix = Path(args.matrix).resolve(strict=True)
    from .figures import output_path
    output = output_path(matrix, "tbtools-heatmap", args.output).resolve()
    if output.suffix.lower() not in {".pdf", ".png", ".svg"} or output.exists():
        raise ValueError("Choose a new PDF, PNG or SVG output path.")
    import tempfile
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as folder:
        staged = Path(folder, output.name)
        port = int(os.environ.get("OGGI_TBTOOLS_PORT", "8765"))
        request = {"jsonrpc": "2.0", "id": 1, "method": "AmazingHeatMap.process",
                   "params": {"matrixPath": str(matrix), "outputPath": str(staged), "options": {"showWindow": False}}}
        url = f"http://127.0.0.1:{port}/rpc"
        try:
            with build_opener(ProxyHandler({})).open(Request(url, json.dumps(request).encode(),
                    {"Content-Type": "application/json"}), timeout=120) as response:
                data = json.load(response)
        except OSError as exc:
            raise ValueError(f"Could not reach local TBtools-II on port {port}. Open TBtools-II with its RPC service enabled.") from exc
        if not data.get("result", {}).get("ok") or not staged.is_file() or not staged.stat().st_size:
            raise ValueError(f"TBtools did not produce the figure: {data.get('error') or data.get('result')}")
        with staged.open("rb") as src, output.open("xb") as dst:
            import shutil
            shutil.copyfileobj(src, dst)
    print(output)
