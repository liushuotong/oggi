"""Local, read-only table evidence for chat. Never evaluate expressions or return raw rows."""
import csv
from decimal import Decimal, InvalidOperation
from pathlib import Path
import re

from .instructions import _PRIVATE


def _column(text):
    if not text.strip() or len(text)>120 or not text.isprintable() or _PRIVATE.search(text):
        raise ValueError("Invalid or sensitive column name")
    return text


def inspect(workspace, request, cancel):
    base=Path(workspace).resolve()
    path=(base/request["path"]).resolve(strict=True)
    if not path.is_relative_to(base) or not path.is_file() or path.suffix.lower() not in (".csv",".tsv"):
        raise ValueError("Choose a CSV or TSV file inside this project.")
    relative=path.relative_to(base)
    if any(part.startswith(".") for part in relative.parts):
        raise ValueError("Hidden configuration and state files are excluded.")
    metric=request.get("column","")
    groups=request.get("group_by",[])
    filters=request.get("filters",[])
    if (len(groups)>3 or len(filters)>10 or not all(isinstance(k,str) and k for k in groups+filters)
            or len(set(groups))!=len(groups)):
        raise ValueError("Use up to three distinct group columns and ten field=value filters.")
    conditions=[]
    for field in filters:
        key,sep,value=field.partition("=")
        if not key or not sep:
            raise ValueError("Expected field=value")
        conditions.append((key,value))
    aggregate=bool(metric or groups or conditions)
    with path.open(encoding="utf-8-sig",newline="") as src:
        reader=csv.reader(src,delimiter="\t" if path.suffix.lower()==".tsv" else ",",strict=True)
        names=next(reader,[])
        if not names or len(names)>256 or len(set(names))!=len(names):
            raise ValueError("Need a header with 1–256 unique column names.")
        names=[_column(n) for n in names]
        result=dict(path=relative.as_posix(),columns=names)
        if not aggregate:
            return result
        if path.stat().st_size>32*1024*1024:
            raise ValueError("Too large for a chat summary. Prepare a dedicated analysis.")
        fields=groups+[k for k,_ in conditions]+([metric] if metric else [])
        if any(key not in names for key in fields):
            raise ValueError("Unknown field. Inspect column names and use their exact spelling.")
        if any(re.search(r"secret|password|token|access.key|credential|api.key|email|phone|(?:patient|participant|donor|person)[._ -]?(?:id|name)",key,re.I) for key in fields):
            raise ValueError("Sensitive field excluded")
        buckets={}
        total=matched=0
        for row in reader:
            if cancel.is_set():
                raise InterruptedError("Cancelled")
            if not row:
                continue
            if len(row)!=len(names):
                raise ValueError(f"Inconsistent column count at line {reader.line_num}")
            total+=1
            values=dict(zip(names,row))
            if not all(values[key]==value for key,value in conditions):
                continue
            matched+=1
            group=tuple(values[k] for k in groups)
            if any(len(val)>80 or _PRIVATE.search(val) or not val.isprintable() or "@" in val for val in group):
                raise ValueError("Long or sensitive group value excluded")
            bucket=buckets.setdefault(group,dict(group=dict(zip(groups,group)),n=0))
            if len(buckets)>50:
                raise ValueError("Too many groups. Choose a categorical column or narrow the filters.")
            bucket["n"]+=1
            if metric:
                raw=values[metric].strip()
                if raw.casefold() in ("","na","nan","null","n/a"):
                    bucket["missing"]=bucket.get("missing",0)+1
                    continue
                try:
                    number=Decimal(raw)
                except InvalidOperation:
                    raise ValueError(f"Non-numeric value at line {reader.line_num}") from None
                if not number.is_finite() or abs(number.adjusted())>300:
                    raise ValueError("Invalid numeric range")
                bucket["sum"]=bucket.get("sum",Decimal(0))+number
                bucket["min"]=min(bucket.get("min",number),number)
                bucket["max"]=max(bucket.get("max",number),number)
        for item in buckets.values():
            if "sum" in item:
                item["mean"]=item["sum"]/(item["n"]-item.get("missing",0))
                for k in ("min","max","sum","mean"):
                    item[k]=str(item[k])
        result.update(total_rows=total,matched=matched,metric=metric or None,groups=list(buckets.values()))
        return result
