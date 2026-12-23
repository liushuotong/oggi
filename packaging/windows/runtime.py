"""Cross-stage the portable Windows x64 Python runtime only. Run with Python 3.11+."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
CROSS = ROOT / "build/cross"
URL = ("https://github.com/astral-sh/python-build-standalone/releases/download/20261215/"
       "cpython-3.11.18%2B20261215-x86_64-pc-windows-msvc-install_only_stripped.tar.gz")
DIGEST = "6d08094757f2f7a0dc7bd6f64bdbd4cab2210c4ba203344cd496b1d506c0379e"
# CPython 3.11, x86_64-pc-windows-msvc. Include Windows-only dependencies even
# on non-Windows hosts, since pip evaluates some platform markers on the host.
WHEELS = """
annotated-types==0.8.0 --hash=sha256:f072f4d804ea359e4eaf198b1af7a8b0943881a87f31bb764f8bf219bb9419e0
anyio==4.16.0 --hash=sha256:c66ae634e0b8228396b801741beb3294326d4b6102f7bba4041c0dfb58c29026
attrs==26.1.0 --hash=sha256:c647aa4a12dfbad9333ca4e71fe62ddc36f4e63b2d260a37a8b83d2f043ac309
biopython==1.89 --hash=sha256:8a703c17e37d65df06ffbf8d14d098d8d3d7f5a9b071f974eae4f1541b74eee8
certifi==2026.11.20 --hash=sha256:7422df25243767b9877031a2248cb14d09ddac9beee846f4cef3d5c9191d488f
cffi==2.1.1 --hash=sha256:42f6930c31dc7f50732c9ae793c2786c7b6b044195967bbdde40bb9be81c4cc0
click==8.5.1 --hash=sha256:8bb5376d2006950386f8c6427613334a2acadc5f559cb80e638d00b4df957e37
cloudpickle==3.1.3 --hash=sha256:1654f4f18e416447210a63c5c25a135d65a292156aa5fa519dfa4baf7726dddb
colorama==0.4.6 --hash=sha256:4f1d9991f5acc0ca119f9d443620b77f9d6b33703e51011c16baf57afb285fc6
contourpy==1.3.3 --hash=sha256:3519428f6be58431c56581f1694ba8e50626f2dd550af225f82fb5f5814d2a42
cryptography==51.0.1 --hash=sha256:f2fba05f966c2b3e7f04b7978ffaf79c6c857d1535b8345968bd81958ff3f89b
cycler==0.12.1 --hash=sha256:85cef7cff222d8644161529808465972e51340599459b8ac3ccbac5a854e0d30
fonttools==4.69.1 --hash=sha256:0bac72578753c83e902f44be7c881b8b415569da7ce815a192603729ef30eba8
h11==0.16.0 --hash=sha256:63cf8bbe7522de3bf65932fda1d9c2772064ffb3dae62d55932da54b31cb6c86
hdbscan==0.8.44 --hash=sha256:df6d6268022747a60c9990cecf446bc7a71621ff92bc51c86f5958d1cd451870
httpcore==1.0.9 --hash=sha256:2d400746a40668fc9dec9810239072b40b4484b640a8c38fd654a024c7a1bf55
httpx==0.29.0 --hash=sha256:6734dcf742ced6e8018e45d3f9f7728975b6b3e1085a24f3e2c056069d858bd1
httpx-sse==0.4.3 --hash=sha256:0ac1c9fe3c0afad2e0ebb25a934a59f4c7823b60792691f779fad2c5568830fc
idna==3.22 --hash=sha256:31a31af1332d71003834bba75d6ace36b5c68932a27e803d745d3fb0e78988e4
joblib==1.6.0 --hash=sha256:3dbbf9f6e4b592a2357b854608e980fe6390d131d7a82f011a377ef2ebef7aba
json5==0.17.3 --hash=sha256:2c8b22a893c35cd6a3c5ccbf1dd1c7d02c25dc1b5897fea658f9bf08c2e05f9a
jsonschema==4.26.0 --hash=sha256:d489f15263b8d200f8387e64b4c3a75f06629559fb73deb8fdfb525f2dab50ce
jsonschema-specifications==2025.9.1 --hash=sha256:98802fee3a11ee76ecaca44429fda8a41bff98b00a0f2838151b113f210cc6fe
kiwisolver==1.5.1 --hash=sha256:1a7587dc335f2c0f5bd577fd0540bd16c66006bdb60f759a1059f025e6c4f071
matplotlib==3.11.2 --hash=sha256:a24d5fd36e4f0e742c3851dcd20810e56a95633a342e4bf6cb591c678e8fe61f
mcp==1.30.0 --hash=sha256:666edb5009503e1047c9d60346a756f94b261f05cc2625f23d41c728ffc484d0
narwhals==2.31.0 --hash=sha256:0c24d825592f8dee23e9fc869d7a129456481f6e7708def3091d04f68efafde6
networkx==3.6.1 --hash=sha256:d47fbf302e7d9cbbb9e2555a0d267983d2aa476bac30e90dfbe5669bd57f3762
pypdfium2==5.16.0 --hash=sha256:20b6c37a2e88c2f8a446f4c64fa782fb55851202026bff743583be7ea7be47dc
numpy==2.4.6 --hash=sha256:1e254a00cdf42b1e4d5b3d68d33af63268d41340d8885df2ab6470f2e1500147
packaging==26.4 --hash=sha256:81383611a09c1bc0b08b76e0fd5829d7c6824c65b27a6aee339da133f4233ea2
pandas==3.1.2 --hash=sha256:8d05bf79cd3527d60b2d43f64f3463ed959697e5eada0e26dcfb742d49058441
pillow==13.0.0 --hash=sha256:d7710eb676e9bb68965cb045be0d333b4c0d7f9dfbaa7fbf121385b1588683d3
psutil==7.2.2 --hash=sha256:eb7e81434c8d223ec4a219b5fc1c47d0417b12be7ea866e24fb5ad6e84b3d988
pycparser==3.12 --hash=sha256:a076f3f489b39b43ed13563a1dafe42447445bec2e294154ec5c57fcdda4c85e
pydantic==2.14.4 --hash=sha256:653a2ad9f6d8858529c77c72717d0ea991d6c6837fe683246b2f4b2bbfc3fadc
pydantic-core==2.50.5 --hash=sha256:d4ebf349b1b60049e80df5d9ea6725b1b7e434a7d006474b0f664fa72a6b3c75
pydantic-settings==2.16.4 --hash=sha256:4847e7bee4579e8cc3c74beb22e462807270811e6aaadb4d07271a481e9daa75
pyhmmer==0.12.3 --hash=sha256:b237c5e8a1b24076ff511642a61dd75a98e8be9b7636ff3d7f38eea78ffa5b1e
pyjwt==2.15.1 --hash=sha256:42d59d631f7768a1028a64c7ff581a9bf7519804daf91fc5b6c56e30eec5e193
pyparsing==3.3.4 --hash=sha256:908d480b884e4c8418067f47abf4c4a90ac920b2b4e9436d6ca18080337b2dac
python-dateutil==4.0.0 --hash=sha256:a5e246f79eb80475e691bf93862cead98decd8a498cf53ba0516fcdc0f50dc1c
python-dotenv==1.2.4 --hash=sha256:42269a8a5b3fd54ffa6f3d84b18abed50064717576b4ecf03dc4a55d8aa04fdc
python-multipart==0.0.37 --hash=sha256:d5b93904aa435d764f9fe8136daf870671aeaba51655be8c1112131bfe8369cd
pywin32==312 --hash=sha256:d11417d84412f859b722fad0841b3614459ed0047f7542d8362e77884f6b6e8a
quickjs==1.19.4 --hash=sha256:d730ccbf65040a246105cceaafff7da9c67fe7c4a0832489c0982c153161b83c
referencing==0.37.0 --hash=sha256:381329a9f99628c9069361716891d34ad94af76e461dcb0335825aecc7692231
rpds-py==2026.9.1 --hash=sha256:ce4d4f52e2a4324396caddbd45a97d8d7be5f42edd25d2355282a9c34f9b2f7f
scikit-learn==1.9.1 --hash=sha256:220fa18152852a5ce29c49e1eaba9d44ec44631cd2e5cf65f5a40eafa5ab3412
scipy==1.17.1 --hash=sha256:d30e57c72013c2a4fe441c2fcb8e77b14e152ad48b5464858e07e2ad9fbfceff
sse-starlette==4.0.1 --hash=sha256:6541e721b83e15231fff916d9880249e60a857076ef4366e0006b379584074c5
starlette==1.11.2 --hash=sha256:90b90d0111f9dee1411d613b4a57efb31e6cd8c3f506efddd5f7b15dd32e1aa1
threadpoolctl==3.8.0 --hash=sha256:f1b49c82704d50f13ffae019c727b0fa4f6791a58f48f06a09c45face1be66da
typing-extensions==4.16.0 --hash=sha256:481caa481374e813c1b176ada14e97f1f67a4539ce9cfeb3f350d78d6370c2e8
typing-inspection==0.4.5 --hash=sha256:bc210535442b39e1bf2805e0c7a17dfd6a4ace760c84c7f7d16245d23a6b1c39
tzdata==2026.6 --hash=sha256:0a10eec6e13ef16b627fabed9a5f2ba61a62b1c67f327305f4e7e412a70b4aec
uvicorn==0.58.0 --hash=sha256:438461e63406d4d7688c70cfe5b83ac9bbb3dae0554e653fe4d154c64665603e
"""


def check_pe(path):
    with path.open("rb") as f:
        if f.read(2) != b"MZ":
            raise ValueError(f"Not a Windows executable: {path.name}")
        f.seek(60)
        f.seek(struct.unpack("<I", f.read(4))[0])
        if f.read(6) != b"PE\0\0\x64\x86":
            raise ValueError(f"Not a Windows x64 executable: {path.name}")


def stage(cache, destination, offline):
    if destination.exists():
        raise FileExistsError(f"Choose an empty destination to keep existing files: {destination}")
    cache.mkdir(parents=True, exist_ok=True)
    archive = cache / "standalone.tar.gz"
    if not archive.exists() and not offline:
        partial = cache / "standalone.partial"
        urllib.request.urlretrieve(URL, partial)
        if hashlib.sha256(partial.read_bytes()).hexdigest() != DIGEST:
            raise ValueError("Invalid standalone Python download")
        partial.replace(archive)
    if hashlib.sha256(archive.read_bytes()).hexdigest() != DIGEST:
        raise ValueError("Invalid standalone Python archive")
    wheels = cache / "wheels"
    wheels.mkdir(exist_ok=True)
    lock = cache / "windows-cp311.txt"
    lock.write_text(WHEELS.strip() + "\n", encoding="ascii")
    pip = [sys.executable, "-m", "pip", "--disable-pip-version-check"]
    platform = ["--platform", "win_amd64", "--implementation", "cp", "--python-version", "3.11",
                "--only-binary=:all:", "--no-deps", "--require-hashes", "-r", str(lock)]
    if not offline:
        subprocess.run([*pip, "download", "-d", wheels, *platform], check=True)

    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent.parent) as folder:
        temp = Path(folder)
        with tarfile.open(archive, "r:gz") as source:
            source.extractall(temp, filter="data")
        runtime = temp / "python"
        site = runtime / "Lib/site-packages"
        subprocess.run([*pip, "install", "--no-index", "--find-links", wheels, "--no-compile",
                        "--target", site, *platform], check=True)
        # The site target's generated entry points contain the build interpreter
        # path. The launcher uses python.exe/pythonw.exe and module entry points.
        for directory in (site / "bin", site / "Scripts", runtime / "Scripts"):
            if directory.is_dir():
                shutil.rmtree(directory)
        for file in ("python.exe", "pythonw.exe", "python311.dll"):
            check_pe(runtime / file)
        for file in site.rglob("*.pyd"):
            check_pe(file)
        for file in ["Lib/os.py"]:
            if not (runtime / file).is_file():
                raise FileNotFoundError(file)
        if list(runtime.glob("*._pth")):
            raise ValueError("Unexpected isolated search path override")
        metadata = {"python": "3.11.18", "archive": URL, "sha256": DIGEST,
                    "packages": [line.split()[0] for line in WHEELS.splitlines() if line]}
        (runtime / "runtime.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")
        runtime.rename(destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=CROSS / "windows-cache")
    parser.add_argument("--dest", type=Path, default=CROSS / "windows/oggi/runtime")
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    stage(args.cache.resolve(), args.dest.resolve(), args.offline)
