"""Launch the installed desktop from Python, keeping the CLI workspace."""
from pathlib import Path
import argparse, subprocess, sys, os

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--workspace",type=Path,default=Path.cwd())
    opts=parser.parse_args()
    if sys.platform=="darwin":
        from oggi.agents.agents.link import open_gui
        return open_gui(opts.workspace)
    command="oggi-desktop.exe" if os.name=="nt" else "oggi-desktop"
    local=Path(sys.prefix).parent/command
    if not local.is_file():
        raise SystemExit("Install the oggi desktop package to launch the GUI.")
    subprocess.Popen([str(local),"--workspace",str(opts.workspace)],
                     creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))

if __name__=="__main__":
    main()
