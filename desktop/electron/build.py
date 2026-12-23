"""Build the offline React bundle and stage a checksum-verified Electron runtime."""
from pathlib import Path
import hashlib,json,os,subprocess,sys,tempfile,urllib.request
from package import stage
here=Path(__file__).resolve().parent
platform=sys.argv[1]
arch={"mac":"darwin-arm64","linux":"linux-x64","windows":"win32-x64"}[platform]
version=json.loads((here/"package.json").read_text())["dependencies"]["electron"]
file=f"electron-v{version}-{arch}.zip"
hashes={line.split()[1].lstrip("*"):line.split()[0] for line in (here/"checksums.txt").read_text().splitlines()}
cache=Path(os.environ.get("OGGI_ELECTRON_CACHE",here/"build/runtime"))
cache.mkdir(parents=True,exist_ok=True)
archive=cache/file
if not archive.exists():
    with tempfile.TemporaryDirectory(dir=cache) as tmp:
        source=f"https://github.com/electron/electron/releases/download/v{version}/{file}"
        data=Path(tmp)/file
        urllib.request.urlretrieve(source,data)
        if hashlib.file_digest(data.open("rb"),"sha256").hexdigest()!=hashes[file]:
            raise ValueError("Invalid Electron archive")
        data.rename(archive)
with archive.open("rb") as src:
    if hashlib.file_digest(src,"sha256").hexdigest()!=hashes[file]:
        raise ValueError("Verify the Electron download")
npm="npm.cmd" if os.name=="nt" else "npm"
subprocess.run([npm,"ci","--no-fund","--no-audit"],cwd=here,check=True,
               env={**os.environ,"ELECTRON_SKIP_BINARY_DOWNLOAD":"1"})
subprocess.run([sys.executable,"-B",here/"catalog.py"],check=True)
subprocess.run([npm,"run","build"],cwd=here,check=True)
with tempfile.TemporaryDirectory() as tmp:
    folder=Path(tmp)
    if sys.platform=="darwin":
        subprocess.run(["ditto","-xk",archive,folder],check=True)
    else:
        subprocess.run(["unzip","-q",archive,"-d",folder],check=True)
    stage(platform,folder,Path(sys.argv[2]).resolve())
