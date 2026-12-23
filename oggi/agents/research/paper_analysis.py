"""Bounded table analyses. Per-observation values stay local to the renderer."""
import csv
import io
import json
import math
import textwrap
from statistics import correlation, mean, median
from threading import RLock

_PLOT_LOCK = RLock()
_MISSING = {"", "na", "n/a", "null", "nan", "."}
KINDS = {"summary", "correlation", "group", "adjusted"}
SPEC = """Use analysis or analyses (up to three). Each item has source (table ID), kind, x
(numeric column), y (numeric for correlation/adjusted, category for group, omit for summary).
Kinds: summary (distribution), group (raw points and median), correlation (Pearson and Spearman),
adjusted (rank residuals after numeric controls, optional categorical block).
For adjusted specify controls as a list of numeric columns, block as one categorical column or null.
Use x_label and y_label for concise English axes with units. Optional color_by is a categorical column
for the scatter plot. Optional sensitivity is a category for leave-one-group-out checks on adjusted
or correlation. Set plate to the same short name for related analyses (up to four panels). Choose scientifically justified contrasts. Do not use identifiers as measurements."""


def table(text, name):
    reader=csv.DictReader(io.StringIO(text), delimiter="\t" if name.lower().endswith(".tsv") else ",")
    fields=reader.fieldnames or []
    if not fields or len(fields)>200 or len(set(fields))!=len(fields):
        raise ValueError("请检查表头和列数")
    rows=list(reader)
    if any(None in row or None in row.values() for row in rows):
        raise ValueError("数据表的列数不一致")
    return fields,rows


def numeric(value):
    return math.isfinite(float(value))


def describe(fields, rows):
    schema={}
    for field in fields:
        values=[r[field].strip() for r in rows if r[field].strip().lower() not in _MISSING]
        info={"valid":len(values),"missing":len(rows)-len(values),"distinct":len(set(values))}
        try:
            info["numeric"]=bool(values) and all(map(numeric,values))
        except ValueError:
            info["numeric"]=False
        schema[field]=info
    return schema


def key(request):
    return (request.get("source"),request.get("kind"),request.get("x"),request.get("y"),
            tuple(request.get("controls") or ()),request.get("block"),request.get("sensitivity"))


def _effect(rows, spec):
    import numpy as np
    from scipy.stats import rankdata
    x,y=spec["x"],spec["y"]
    raw=np.array([(float(r[x]),float(r[y])) for r in rows])
    ranked=rankdata(raw,axis=0)
    result={"pearson":correlation(raw[:,0].tolist(),raw[:,1].tolist()),
            "spearman":correlation(ranked[:,0].tolist(),ranked[:,1].tolist())}
    if spec["kind"]=="correlation":
        return result, raw
    cols=[np.ones(len(rows))]
    for name in spec["controls"]:
        cols.append(rankdata([float(r[name]) for r in rows]))
    if spec.get("block"):
        labels=np.array([r[spec["block"]] for r in rows])
        levels=sorted(set(labels))
        if not 2<=len(levels)<=40:
            raise ValueError("Invalid blocks")
        cols.extend(labels==label for label in levels[1:])
    design=np.column_stack(cols)
    fit,_,rank,_=np.linalg.lstsq(design,ranked,rcond=None)
    if len(rows)-rank<3 or rank!=design.shape[1]:
        raise ValueError("Insufficient degrees of freedom or collinear controls")
    residual=ranked-design@fit
    if np.min(np.linalg.norm(residual,axis=0))<1e-8:
        raise ValueError("Constant residual")
    result["partial_rank_r"]=float(np.corrcoef(residual.T)[0,1])
    return result,residual


def analyse(sources, request):
    if not isinstance(request,dict) or request.get("kind") not in KINDS:
        raise ValueError("Unknown analysis")
    source=next(s for s in sources if s["id"]==request["source"] and "table" in s)
    fields,rows=table(source["text"],source["name"])
    kind=request["kind"]
    x=request["x"]
    y=None if kind=="summary" else request["y"]
    controls=request.get("controls") or []
    block=request.get("block")
    if not isinstance(controls,list) or len(controls)>12 or (kind!="adjusted" and (controls or block)):
        raise ValueError("Invalid controls")
    if kind=="adjusted" and not (controls or block):
        raise ValueError("Missing controls")
    columns=[x]+([y] if kind!="summary" else [])+controls+([block] if block else [])
    if len(set(columns))!=len(columns) or not set(columns)<=set(fields):
        raise ValueError("Invalid columns")
    nums=[x]+([y] if kind in {"adjusted","correlation"} else [])+controls
    valid=[r for r in rows if all(r[k].strip().lower() not in _MISSING for k in columns)
           and all(numeric(r[k]) for k in nums)]
    if len(valid)<2:
        raise ValueError("Insufficient observations")
    result=dict(kind=kind,source=source["id"],x=x,y=y,n=len(valid),omitted=len(rows)-len(valid))
    values=[float(r[x]) for r in valid]
    plot={"values":values}
    for axis in ("x","y"):
        label=request.get(axis+"_label")
        if isinstance(label,str) and label.isascii() and label.isprintable() and 0<len(label)<=65:
            result[axis+"_label"]=label
    if kind=="group":
        groups={}
        for r,v in zip(valid,values):
            groups.setdefault(r[y].strip(),[]).append(v)
        if not 2<=len(groups)<=20:
            raise ValueError("Expected 2–20 groups")
        result["groups"]={k:dict(n=len(v),mean=mean(v),median=median(v)) for k,v in groups.items()}
        plot["groups"]=groups
    elif kind=="summary":
        result.update(mean=mean(values),median=median(values),minimum=min(values),maximum=max(values))
    else:
        if kind=="adjusted":
            result.update(controls=controls,block=block)
        metrics,plot["points"]=_effect(valid,result)
        result.update(metrics)
        color=request.get("color_by") or block
        if color in fields and 2<=len({r[color] for r in valid})<=12:
            result["color_by"]=color
            plot["color"]=[r[color] for r in valid]
        remove=request.get("sensitivity")
        if remove:
            if remove not in fields or not 2<=len({r[remove] for r in valid})<=20:
                raise ValueError("Check the sensitivity column")
            result.update(sensitivity=remove,leave_out={})
            for name in sorted({r[remove] for r in valid}):
                subset=[r for r in valid if r[remove]!=name]
                try:
                    effect,_=_effect(subset,result)
                    result["leave_out"][name]={"n":len(subset),**effect}
                except (ArithmeticError,ValueError):
                    result["leave_out"][name]={"n":len(subset),"unestimable":True}
    json.dumps(result,allow_nan=False)
    return result,plot


def measure(sources,request):
    return analyse(sources,request)[0]


def _label(s):
    return str(s).replace("_"," ").strip()


def caption(r, sensitivity=False):
    suffix=f"n = {r['n']}, omitted = {r['omitted']}"
    x=_label(r.get("x_label",r["x"]))
    y=_label(r.get("y_label",r["y"]))
    if sensitivity:
        return f"Leave-one-group-out estimates by {_label(r['sensitivity'])}. Full sample {suffix}."
    if r["kind"]=="group":
        return f"{x} by {y}. Points show observations, black marks show medians ({suffix})."
    if r["kind"]=="summary":
        return f"Distribution of {x} ({suffix})."
    if r["kind"]=="adjusted":
        factors=[*r["controls"]]+([r["block"]] if r["block"] else [])
        return f"{y} versus {x}. Rank residuals adjusted for {', '.join(map(_label,factors))} ({suffix})."
    return f"{y} versus {x} ({suffix})."


def _draw(ax,r,plot,sensitivity,narrow):
    if r['kind']=='custom':
        from .artwork import draw
        draw(ax,plot)
        return
    import numpy as np
    names=list(r.get("leave_out" if sensitivity else "groups",{}))
    x=_label(r.get("x_label",r["x"]))
    y=_label(r.get("y_label",r["y"]))
    ax.tick_params(length=2,width=.55,pad=2)
    if sensitivity:
        field="partial_rank_r" if r["kind"]=="adjusted" else "pearson"
        pairs=[(k,v[field]) for k,v in r["leave_out"].items() if field in v]
        pairs.sort(key=lambda q:q[1])
        if not pairs:
            raise ValueError("No estimable sensitivity results")
        ax.axvline(0,color="#c0c0c0",lw=.6)
        ax.axvline(r[field],color="#D6604D",lw=.8,label=f"Full sample ({r[field]:.3f})")
        ax.scatter([v for k,v in pairs],range(len(pairs)),s=13,c="#4393C3",edgecolors="none")
        lo,hi=min(v for _,v in pairs),max(v for _,v in pairs)
        width=max(hi-lo,abs(hi),abs(lo),.05)
        ax.set_xlim(min(0,lo,r[field])-.06*width,max(0,hi,r[field])+.24*width)
        for idx,(_,v) in enumerate(pairs):
            ax.annotate(f'{v:.3f}',(v,idx),xytext=(5,0),textcoords='offset points',va='center',fontsize=6)
        ax.set_yticks(range(len(pairs)),[_label(k) for k,v in pairs])
        ax.set_ylabel("Omitted group")
        ax.set_xlabel("Partial rank correlation" if field=="partial_rank_r" else "Pearson r")
        ax.legend(loc="lower right",frameon=False,bbox_to_anchor=(1,1),borderaxespad=0)
    elif names:
        rng=np.random.default_rng(7)
        for i,name in enumerate(names):
            vals=plot["groups"][name]
            ax.scatter(vals,i+rng.uniform(-.22,.22,len(vals)),s=8,c="#4393C3",alpha=.70,
                       edgecolors="none",rasterized=len(vals)>1000)
            ax.vlines(median(vals),i-.29,i+.29,color="black",lw=1.2)
        ax.set_yticks(range(len(names)),[f"{_label(k)}  (n={r['groups'][k]['n']})" for k in names])
        ax.set_ylim(len(names)-.5,-.5)
        ax.set_xlabel(textwrap.fill(x,width=34 if narrow else 60))
        ax.set_ylabel(textwrap.fill(y,width=35))
    elif r["kind"]=="summary":
        ax.hist(plot["values"],bins=min(36,max(4,round(r["n"]**.5))),rwidth=.94,color="#4393C3")
        ax.set_xlabel(textwrap.fill(x,width=34 if narrow else 60))
        ax.set_ylabel("Observations")
    else:
        pts=plot["points"]
        colors=np.array(plot.get("color",[""]*len(pts)))
        palette=["#4393C3","#D6604D","#69A88D","#8B6BB1","#E69F60","#26547C",
                 "#B64179","#83983D","#009C9A","#806248","#616161","#CD7483"]
        markers=['o','s','^','D','v','P','X','h','<','>','p','*']
        labels=list(dict.fromkeys(colors))
        ncol=2 if narrow else 3
        ordered=[i for col in range(ncol) for i in range(col,len(labels),ncol)]
        for idx in ordered:
            k,c=labels[idx],palette[idx]
            data=pts[colors==k]
            ax.scatter(*data.T,label=_label(k),marker=markers[idx],s=11,alpha=.84,edgecolors="none",c=c,rasterized=len(pts)>2000)
        if "color" in plot:
            ax.legend(frameon=False,bbox_to_anchor=(.5,1.01),loc="lower center",ncol=2 if narrow else 3,handletextpad=.2,columnspacing=.5,handlelength=1,borderaxespad=0,fontsize=6.5 if narrow else 7)
        adj=r["kind"]=="adjusted"
        if adj:
            ax.axhline(0,c="#cccccc",lw=.45,zorder=0)
            ax.axvline(0,c="#cccccc",lw=.45,zorder=0)
        ax.set_xlabel(textwrap.fill(x+(" (rank residual)" if adj else ""),width=36 if narrow else 56))
        ax.set_ylabel(textwrap.fill(y+(" (rank residual)" if adj else ""),width=37 if narrow else 50))

def render(r, plot, *, sensitivity=False):
    return render_panels([(r,plot,sensitivity)])


def render_panels(panels, *, roomy=False, lower=False):
    """Lay out one to four measured panels at final print dimensions."""
    import matplotlib as mpl
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from matplotlib.font_manager import fontManager
    n=len(panels)
    if not 1<=n<=4:
        raise ValueError("Expected 1–4 analyses")
    family="Arial" if any(f.name=="Arial" for f in fontManager.ttflist) else "DejaVu Sans"
    style={"font.family":family,"font.size":7 if n>1 else 6,"pdf.fonttype":42,"svg.fonttype":"none",
           "svg.hashsalt":"oggi-figures","text.parse_math":False,"axes.linewidth":.55,
           "axes.spines.top":False,"axes.spines.right":False,"axes.grid":False,
           "axes.labelcolor":"black","text.color":"black","figure.facecolor":"white"}
    with _PLOT_LOCK,mpl.rc_context(style):
        cols=1 if n==1 or (roomy and n==2) else 2
        rows=(n+cols-1)//cols
        width=178 if n>1 else 118
        maxgroups=max(len(r.get("leave_out" if sens else "groups",{})) for r,p,sens in panels)
        height=rows*max((100 if roomy else 82) if n>1 else 74,19+maxgroups*5)
        fig=Figure(figsize=(width/25.4,height/25.4),dpi=160,layout="constrained")
        fig.get_layout_engine().set(w_pad=.065,h_pad=.075,wspace=.04,hspace=.05)
        canvas=FigureCanvasAgg(fig)
        grid=fig.add_gridspec(rows,cols)
        axes=[]
        for i,(r,plot,sens) in enumerate(panels):
            span=n==3 and i==2
            ax=fig.add_subplot(grid[i//cols,:] if span else grid[i//cols,i%cols])
            _draw(ax,r,plot,sens,cols>1 and not span)
            axes.append(ax)
            if n>1:
                ax.set_title(chr((97 if lower else 65)+i),loc="left",fontweight="bold",fontsize=11,pad=7)
        canvas.draw()
        boxes=[ax.get_tightbbox(canvas.get_renderer()) for ax in axes]
        if any(box.x0<-1 or box.y0<-1 or box.x1>fig.bbox.width+1 or box.y1>fig.bbox.height+1
               for box in boxes) or any(b.overlaps(c) for i,b in enumerate(boxes) for c in boxes[:i]):
            if not roomy:
                return render_panels(panels,roomy=True,lower=lower)
            raise ValueError("Figure layout overflow")
        out={}
        for ext,metadata in (("pdf",{"CreationDate":None}),("svg",{"Date":None}),("png",{})):
            buf=io.BytesIO()
            fig.savefig(buf,format=ext,dpi=300,metadata=metadata)
            out[ext]=buf.getvalue()
        return out
