"""Local figure programs. The author works from schema, never raw records.
QuickJS can compute geometry but has no host functions. Python owns all files.
"""
import json
import math
import re
from .paper_analysis import table

SPEC="""Design an original scientific figure that could discriminate the approved alternatives, not
a collage or the same effect in different styles. Prefer direct tests, informative controls and
visual comparisons. Use a shared coordinate system or linked panels when justified. You may create
custom geometries such as ordered alignments, trees, networks, trajectories, matrix tiles, interval
plots or contrasts by calculating geometry from the actual table. Do not fabricate coordinates or
simulate data. No external IO. Return JSON {"question":"...","caption":"...","program":"tables=>{...}"}.
If the evidence does not support such a figure, return {"blocked":"specific missing input"}.
program is a deterministic JS expression (no import, Date, random or external libraries).
tables.S1 etc are arrays of records with strings or null (missing). Use Number, filter null first.
Return an array of 1-4 panels. Each has {xlabel,ylabel,marks,xticks?,yticks?,equal?,hide_axes?}.
Each mark is [kind,x,y,u,v,color] using data coordinates; kind is point (u=size 1..28, v=0),
line (u,v=end coordinates), rect (u,v=opposite corner), or text (u=label, v=0).
Use English labels, colors #RRGGBB, up to 3000 marks per panel and 30 text labels. Ticks if used
are arrays of [value,label]. Make scales and denominators explicit. Keep labels short. No identifiers,
raw record text, arbitrary URLs or personal details in a figure. Do not claim that code ran."""


def _number(v):
    if type(v) not in (int,float) or not math.isfinite(v) or abs(v)>1e12:
        raise ValueError("Invalid coordinate")
    return v


def _label(value):
    if not isinstance(value,str) or not value.isprintable() or len(value)>65:
        raise ValueError("Invalid label")
    return value


def execute(sources,program):
    import quickjs
    if not isinstance(program,str) or not 0<len(program)<=18000:
        raise ValueError("Invalid figure program size")
    records={}
    for source in sources:
        if 'table' not in source:
            continue
        _,rows=table(source['text'],source['name'])
        records[source['id']]=[{k:(None if v.strip().lower() in {'','na','nan','n/a','null','.'} else v)
                                for k,v in r.items()} for r in rows]
    if not records:
        raise ValueError("No tabular measurements")
    ctx=quickjs.Context()
    ctx.set_time_limit(2)
    ctx.set_memory_limit(64*1024*1024)
    ctx.set_max_stack_size(512*1024)
    try:
        ctx.eval("globalThis.Date=undefined;Math.random=undefined;")
        raw=ctx.eval("const figure=("+program.strip().rstrip(';')+");JSON.stringify(figure(JSON.parse("+
                     json.dumps(json.dumps(records))+")))")
        if not isinstance(raw,str) or len(raw)>1500000:
            raise ValueError("Invalid figure geometry")
        data=json.loads(raw)
    except (quickjs.JSException,RecursionError,OverflowError) as exc:
        raise ValueError("Invalid figure program") from exc
    if not isinstance(data,list) or not 1<=len(data)<=4:
        raise ValueError("Expected 1–4 panels")
    for panel in data:
        if not isinstance(panel,dict) or not isinstance(panel.get("marks"),list) or not 1<=len(panel["marks"])<=3000:
            raise ValueError("Missing or oversized panel")
        for k in ("xlabel","ylabel"):
            _label(panel.get(k,""))
        for k in ("xticks","yticks"):
            ticks=panel.get(k,[])
            if not isinstance(ticks,list) or len(ticks)>25:
                raise ValueError("Invalid ticks")
            for pos,label in ticks:
                _number(pos)
                _label(label)
        ntext=0
        for m in panel["marks"]:
            if not isinstance(m,list) or len(m)!=6:
                raise ValueError("Invalid mark")
            kind,x,y,u,v,c=m
            _number(x);_number(y);_number(v)
            if kind=="text":
                ntext+=1
                _label(u)
            elif kind in ("line","rect","point"):
                _number(u)
            else:
                raise ValueError("Unsupported mark")
            if ntext>30 or not isinstance(c,str) or not re.fullmatch("#[a-fA-F0-9]{6}",c):
                raise ValueError("Invalid mark style")
    return data


def draw(ax,panel):
    from matplotlib.collections import LineCollection,PolyCollection
    lines=[];colors=[];boxes=[];fills=[];points=[]
    for kind,x,y,u,v,c in panel["marks"]:
        if kind=="point":
            points.append((x,y,min(28,max(1,u)),c))
        elif kind=="line":
            lines.append(((x,y),(u,v)));colors.append(c)
        elif kind=="rect":
            boxes.append(((x,y),(x,v),(u,v),(u,y)));fills.append(c)
        else:
            ax.text(x,y,u,fontsize=6.5,color=c,ha="center",va="center")
    if boxes:
        ax.add_collection(PolyCollection(boxes,facecolors=fills,edgecolors="none"))
    if lines:
        ax.add_collection(LineCollection(lines,colors=colors,linewidths=.7))
    if points:
        x,y,s,c=zip(*points)
        ax.scatter(x,y,s=s,c=c,edgecolors="none",zorder=3)
    ax.autoscale_view()
    ax.margins(.08)
    if panel.get("equal"):
        ax.set_aspect("equal",adjustable="box")
    for k in ("x","y"):
        getattr(ax,"set_"+k+"label")(panel.get(k+"label",""))
        ticks=panel.get(k+"ticks")
        if ticks is not None:
            getattr(ax,"set_"+k+"ticks")([v for v,_ in ticks],[label for _,label in ticks])
    if panel.get("hide_axes"):
        ax.set_axis_off()
