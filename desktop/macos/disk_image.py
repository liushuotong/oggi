"""Build a read-only drag-to-install disk image from a verified app bundle."""
from pathlib import Path
import argparse
import os
import plistlib
import subprocess
from ds_store import DSStore

parser = argparse.ArgumentParser()
parser.add_argument("build",type=Path)
parser.add_argument("output",type=Path)
args = parser.parse_args()
stage = args.build.resolve()/"stage"
app = stage/"oggi.app"
version = plistlib.loads((app/"Contents/Info.plist").read_bytes())["CFBundleShortVersionString"]
subprocess.run(["codesign","--verify","--deep","--strict",app],check=True)
alias = stage/"Applications"
if not alias.is_symlink():
    alias.symlink_to("/Applications")
assert alias.readlink() == Path("/Applications")
name = "安装说明 · Install.txt"
(stage/name).write_text(f"""oggi {version}   /   macOS 14+   /   Apple silicon (arm64)

将 oggi 拖到 Applications，推出磁盘映像，再从应用程序中打开 oggi。
首次启动将使用个人目录下的 oggi 文件夹。点击左侧工作区旁的文件夹按钮切换目录。
应用内置 Python、命令行和终端界面，无需预装 Conda。
本构建使用本地签名，未经 Apple 公证。来自互联网的副本可能被 macOS 阻止。
请先向发行方核实来源和 SHA-256 校验值。
本地工具和 Newick 预览可离线使用。模型对话需在设置中配置服务商。
分析前请检查每个工作流所需的额外软件和数据库。模型会接收当前生效的项目指令和请求内容。

Drag oggi into Applications. Eject the disk image, then launch oggi from Applications.
The initial workspace is the oggi folder in your home directory. Use the folder button
beside Workspaces to select a different directory. No separate Python or Conda setup is needed.

This build is ad hoc signed and has not been notarized by Apple. macOS may block
downloaded copies. Verify the source and the SHA-256 digest with the distributor.
Local tools and Newick preview work offline. To use chat, configure a provider in
Settings. The selected model receives active instructions and request content.

Included
  oggi desktop, terminal and CLI, Python, Rust preprocessing and synteny,
  HMMER, DIAMOND, BLAST+ (blastp, blastn, blastx, tblastn, makeblastdb), MAFFT.

Separate dependencies
  Additional tools such as BUSCO, IQ-TREE, ASTRAL, MMseqs2, OrthoFinder and
  associated databases are required for some workflows.
  Optional providers may need Node.js and the pi provider catalog.

Command line
  /Applications/oggi.app/Contents/Resources/runtime/bin/oggi --help
  /Applications/oggi.app/Contents/Resources/oggi-tui

Notices
  See Contents/Resources/Licenses, the licenses
  included with the Python libraries in the app bundle.
""",encoding="utf-8")
assert {p.name for p in stage.iterdir()} <= {"oggi.app","Applications",name,".DS_Store"}
with DSStore.open(str(stage/".DS_Store"),"w+") as db:
    db["."]["vSrn"]=("long",1)
    db["."]["bwsp"]={"ShowToolbar":False,"ShowStatusBar":False,"ShowSidebar":False,
                     "ShowTabView":False,"ShowPathbar":False,"WindowBounds":"{{180, 150}, {600, 350}}"}
    db["."]["icvp"]={"viewOptionsVersion":1,"backgroundType":0,"arrangeBy":"none",
                     "showIconPreview":True,"showItemInfo":False,"labelOnBottom":True,
                     "iconSize":88.0,"textSize":13.0,"gridSpacing":100.0,"gridOffsetX":0.0,
                     "gridOffsetY":0.0,"scrollPositionX":0.0,"scrollPositionY":0.0}
    db["."]["vstl"]=("type",b"icnv")
    for f,pos in [("oggi.app",(150,90)),("Applications",(450,90)),(name,(300,236))]:
        db[f]["Iloc"]=pos
args.output.parent.mkdir(parents=True,exist_ok=True)
subprocess.run(["hdiutil","create","-quiet","-srcfolder",stage,"-volname","oggi "+version,
                "-fs","HFS+","-format","UDZO","-imagekey","zlib-level=7",args.output],check=True)
subprocess.run(["hdiutil","verify","-quiet",args.output],check=True)
