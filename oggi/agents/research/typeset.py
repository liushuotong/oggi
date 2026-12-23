"""Generate restricted LaTeX. Model output is prose; only the renderer supplies commands."""
from pathlib import Path
import os
import re
import shutil
import subprocess
import tempfile


def escape(text):
    tokens={c:"\\"+c for c in "&%$#_{}"}
    tokens.update({"\\":r"\textbackslash{}", "^":r"\textasciicircum{}", "~":r"\textasciitilde{}",
                   "−":"-","≤":r"$\leq$","≥":r"$\geq$","→":r"$\to$","≈":r"$\approx$",
                   "×":r"$\times$","±":r"$\pm$","²":r"$^2$","°":r"$^\circ$"})
    tokens.update({chr(0x2460+i):str(i+1)+'.' for i in range(12)})
    tokens.update({"–":"--","‒":"--","‖":"||","⁻":"-","⁺":"+","₀":"0","₁":"1","₂":"2","₃":"3","₄":"4","₅":"5","∣":"|","∑":r"$\sum$","∈":r"$\in$","∞":r"$\infty$","≥":r"$\geq$"})
    for c,macro in zip("αβγδελμρστπωΔΣ","alpha beta gamma delta epsilon lambda mu rho sigma tau pi omega Delta Sigma".split()):
        tokens[c]="$\\"+macro+"$"
    return ''.join(tokens.get(c,c) for c in str(text) if c.isprintable() or c=="\n")


def prose(markdown):
    lines=[]
    for line in markdown.splitlines():
        line=line.strip()
        if not line or line.startswith(('~~~','```','![')) or re.fullmatch(r'[ |:\-]+',line):
            continue
        line=re.sub(r'\[([^\]]+)\]\(<?(https?://[^> )]+)>?\)',r'\1 (\2)',line)
        line=line.replace('**','').replace('`','').removeprefix('> ')
        h=re.match(r'^(#{1,5})\s+(.+)',line)
        if h:
            command={1:'section',2:'subsection'}.get(len(h[1]),'subsubsection')
            lines.append('\\'+command+'*{'+escape(h[2])+'}')
        elif line.startswith(('- ','* ')):
            lines.append(r'\noindent\textbullet\quad '+escape(line[2:])+r'\par')
        else:
            lines.append(escape(line)+r'\par')
    return '\n'.join(lines)


def manuscript(markdown,number,plates,refs=()):
    text=r"""\documentclass[11pt,a4paper]{article}
\usepackage[margin=18mm]{geometry}
\usepackage{fontspec,graphicx,hyperref}
\hypersetup{hidelinks}
\setlength{\parindent}{0pt}
\setlength{\parskip}{5pt}
\sloppy
"""
    if re.search(r"[\u3400-\u9fff]",markdown+str(plates)+str(refs)):
        text+=r"""\usepackage{xeCJK}
\IfFontExistsTF{Songti SC}{\setCJKmainfont[BoldFont=Songti SC Bold]{Songti SC}}{
\IfFontExistsTF{Microsoft YaHei}{\setCJKmainfont{Microsoft YaHei}}{\setCJKmainfont{Noto Serif CJK SC}}}
"""
    text+="\\begin{document}\n"+r"{\small oggi \quad / \quad Working manuscript \quad / \quad "+escape(number)+"}\\par\n"
    text+=prose(markdown)
    for k,item in enumerate(plates,1):
        name=item['files']['pdf']
        if not re.fullmatch(r"research-[a-f0-9]{10}-(?:r\d+|supp)-(?:Fig\d+(?:-v2)?|E\d+(?:-sensitivity)?)\.pdf",name):
            raise ValueError("Invalid research figure")
        text+="\n"+r"\par\bigskip\noindent\begin{minipage}{\linewidth}\centering\includegraphics[width=\linewidth,height=.71\textheight,keepaspectratio]{"+name+"}\n"
        text+=r"\par\raggedright\small\textbf{Figure "+str(k)+".} "+escape(item['caption'])+r"\par\end{minipage}\par"+'\n'
    cited=[ref for ref in refs if ref.get("title") and ref["doi"].lower() in markdown.lower()]
    if cited:
        text+="\n\\subsection*{References}\n"
        for ref in cited:
            text+=escape(str(ref['title'])+' ('+str(ref.get('year',''))+'). DOI '+ref['doi'])+r"\par"+'\n'
    return text+"\n\\end{document}\n"


def compile_pdf(source,folder,plates,*,offline=False):
    """No user-supplied TeX, shell escape, external figure paths or inherited API secrets."""
    tectonic=shutil.which("tectonic")
    xe=shutil.which("xelatex")
    if not (tectonic or xe):
        raise RuntimeError("找不到 Tectonic 或 XeLaTeX，已保留 LaTeX 源文件")
    with tempfile.TemporaryDirectory(prefix="oggi-print-") as tmp:
        root=Path(tmp)
        for item in plates:
            name=item['files']['pdf']
            f=folder/name
            if f.name!=name or f.is_symlink() or not f.is_file() or f.stat().st_size>32_000_000:
                raise ValueError("Invalid chart file")
            shutil.copyfile(f,root/name)
        (root/'paper.tex').write_text(source,encoding='utf-8')
        env={k:v for k,v in os.environ.items() if k.upper() in {
            'PATH','HOME','LANG','USERPROFILE','APPDATA','LOCALAPPDATA','TEMP','TMP','TMPDIR',
            'SYSTEMROOT','XDG_CACHE_HOME','TECTONIC_CACHE_DIR','HTTPS_PROXY','HTTP_PROXY','NO_PROXY','SSL_CERT_FILE'}}
        env.update(openin_any="p",openout_any="p",SOURCE_DATE_EPOCH="1609459200")
        cmd=([tectonic,"--untrusted","--keep-logs"]+(["--only-cached"] if offline else [])+["paper.tex"]
             if tectonic else [xe,"-no-shell-escape","-interaction=nonstopmode","-halt-on-error","paper.tex"])
        result=subprocess.run(cmd,cwd=tmp,env=env,stdin=subprocess.DEVNULL,capture_output=True,timeout=240)
        if result.returncode or not (root/'paper.pdf').is_file():
            raise RuntimeError("LaTeX 编译失败，请检查字体、宏包和离线缓存")
        pdf=(root/"paper.pdf").read_bytes()
        if not pdf.startswith(b'%PDF-'):
            raise ValueError("Invalid PDF")
        return pdf
