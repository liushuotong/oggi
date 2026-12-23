"""Sign nested Mach-O files before signing the outer macOS app."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys

app = Path(sys.argv[1]).resolve()
def sign(path):
    subprocess.run(["codesign","--force","--sign","-","--timestamp=none",path],check=True,
                   stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)

def binary(path):
    if path.is_symlink() or not path.is_file(): return False
    if path.suffix not in (".so",".dylib","") and not path.stat().st_mode & 0o111: return False
    with path.open("rb") as f:
        return f.read(4).hex() in {"cffaedfe","cafebabe","cafebabf","feedfacf"}

bins = [p for p in (app/"Contents/Resources").rglob("*") if binary(p)]
with ThreadPoolExecutor(max_workers=6) as pool:
    list(pool.map(sign,bins))
sign(app)
subprocess.run(["codesign","--verify","--deep","--strict",app],check=True)
print(len(bins),"runtime binaries signed")
