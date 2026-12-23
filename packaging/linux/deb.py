"""Turn the portable Linux tree into a Debian amd64 package, without root."""
import argparse
import hashlib
from io import BytesIO
from pathlib import Path
import tarfile
import tempfile

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument("source",type=Path)
parser.add_argument("output",type=Path)
args=parser.parse_args()
source=args.source.resolve()
assert (source/"oggi-desktop").is_file()
version={}
exec((source/"runtime/lib/python3.11/site-packages/oggi/_version.py").read_text(),version)
version=version["__version__"]
payload=[p for p in source.rglob("*") if p.is_file()]
size=sum(p.stat().st_size for p in payload)//1024
control=f"""Package: oggi
Version: {version}
Architecture: amd64
Maintainer: oggi contributors <contributors@oggi.invalid>
Section: science
Priority: optional
Installed-Size: {size}
Depends: libgtk-3-0, libnss3, libasound2, libgbm1, libxkbcommon0, libatk-bridge2.0-0, libc6 (>= 2.35), libx11-6, libxft2, libxss1, libxext6, libfontconfig1, libxrender1, ca-certificates
Recommends: x-terminal-emulator, git
Description: Plant gene families, synteny and phylogeny
 Native desktop, command-line tools and terminal agent for plant pangenomes.
"""
entry="""[Desktop Entry]
Type=Application
Name=oggi
Comment=Plant gene families, synteny and phylogeny
Exec=/opt/oggi/oggi-desktop
Icon=/opt/oggi/oggi.png
Categories=Science;Biology;
Terminal=false
"""
def add(t,name,data):
    f=tarfile.TarInfo(name)
    data=data.encode()
    f.size=len(data)
    f.mode=0o644
    t.addfile(f,BytesIO(data))
def fixed(info):
    info.uid=info.gid=0
    info.uname=info.gname="root"
    if not info.issym():info.mode=0o755 if info.isdir() or info.mode & 0o111 else 0o644
    return info
def ar(out,name,path):
    n=path.stat().st_size
    out.write(f"{name+'/':16}{0:<12}{0:<6}{0:<6}{'100644':<8}{n:<10}\x60\n".encode())
    with path.open('rb') as f:
        while data:=f.read(1048576):out.write(data)
    if n%2:out.write(b"\n")
with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp)
    (root/"debian-binary").write_text("2.0\n")
    with tarfile.open(root/"control.tar.gz","w:gz") as t:add(t,"./control",control)
    with tarfile.open(root/"data.tar.gz","w:gz",compresslevel=5) as t:
        t.add(source,"./opt/oggi",filter=fixed)
        add(t,"./usr/share/applications/oggi.desktop",entry)
        for name in ("oggi","oggi-desktop"):
            link=tarfile.TarInfo("./usr/bin/"+name)
            link.type=tarfile.SYMTYPE
            link.linkname="/opt/oggi/"+name
            link.mode=0o777
            t.addfile(link)
    with args.output.open("xb") as out:
        out.write(b"!<arch>\n")
        for name in ("debian-binary","control.tar.gz","data.tar.gz"):ar(out,name,root/name)
print(args.output,hashlib.sha256(args.output.read_bytes()).hexdigest())
