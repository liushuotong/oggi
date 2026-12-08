"""Place the verified Windows runtime behind the Conda environment's oggi command."""
import os
from pathlib import Path
from zipfile import ZipFile

version = os.environ["PKG_VERSION"]
prefix = Path(os.environ["PREFIX"])
bundle = Path(os.environ["RECIPE_DIR"]).parent / "dist" / f"oggi-{version}-windows-x64.zip"
destination = prefix / "Library/libexec"
with ZipFile(bundle) as archive:
    required = {
        "oggi/oggi.exe", "oggi/bin/mcl/mcl.exe", "oggi/bin/mcl/cygwin1.dll",
        f"oggi/runtime/Lib/site-packages/oggi-{version}.dist-info/METADATA",
    }
    if not required.issubset(archive.namelist()):
        raise ValueError(f"Incomplete or mismatched Windows bundle: {bundle}")
    archive.extractall(destination)
scripts = prefix / "Scripts"
scripts.mkdir(parents=True, exist_ok=True)
(scripts / "oggi.bat").write_bytes(b'@"%~dp0..\\Library\\libexec\\oggi\\oggi.exe" %*\r\n@exit /b %ERRORLEVEL%\r\n')
