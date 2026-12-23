"""Versioned local plant genome library, using NCBI Datasets and assembly checksums."""
from hashlib import md5
import json
from pathlib import Path
import re
import tempfile
from urllib.parse import urlencode
from urllib.request import urlopen
import time

_API = "https://api.ncbi.nlm.nih.gov/datasets/v2/"
_FTP = "https://ftp.ncbi.nlm.nih.gov/genomes/all/"
_FILES = ("genomic.fna.gz", "protein.faa.gz", "genomic.gff.gz")
_FAMILIES = {"禾本科":"Poaceae", "豆科":"Fabaceae", "十字花科":"Brassicaceae", "茄科":"Solanaceae",
             "蔷薇科":"Rosaceae", "菊科":"Asteraceae", "葫芦科":"Cucurbitaceae", "兰科":"Orchidaceae",
             "锦葵科":"Malvaceae", "葡萄科":"Vitaceae", "芸香科":"Rutaceae", "大戟科":"Euphorbiaceae"}


def root():
    return Path.home()/".local/share/oggi/genomes"


def _json(path, **params):
    with urlopen(_API+path+"?"+urlencode(params), timeout=30) as response:
        return json.load(response)


def lookup(text):
    text = _FAMILIES.get(text.strip(), text.strip())
    if not re.fullmatch(r"[A-Za-z]{3,64}|[0-9]{1,10}",text):
        raise ValueError("请输入植物科的拉丁名或分类编号 / Enter a plant family name or taxon ID")
    taxa = _json("taxonomy/taxon/"+text).get("taxonomy_nodes", [])
    tax = taxa[0].get("taxonomy", {}) if len(taxa)==1 else {}
    family = tax.get("organism_name","")
    if (tax.get("rank")!="FAMILY" or 33090 not in tax.get("lineage",[])
            or not re.fullmatch("[a-zA-Z]+",family)):
        raise ValueError("未找到对应的植物科 / Unknown plant family")
    found = {}
    params = {"page_size":250,"filters.has_annotation":"true","filters.reference_only":"true"}
    while True:
        time.sleep(0.36)
        page = _json("genome/taxon/"+str(int(tax["tax_id"]))+"/dataset_report", **params)
        for item in page.get("reports",[]):
            accession = item.get("accession","")
            if not re.fullmatch(r"GCF_\d{9}\.\d+",accession) or not item.get("annotation_info"):
                continue
            found[accession] = dict(family=family, accession=accession,
                                    species=item["organism"]["organism_name"],
                                    bases=int(item.get("assembly_stats",{}).get("total_sequence_length",0)))
        token=page.get("next_page_token")
        if not token:break
        if token==params.get("page_token"):raise ValueError("Repeated NCBI page")
        params["page_token"]=token
    return sorted(found.values(),key=lambda row:row["species"])


def _local(folder):
    return all(not p.is_symlink() and p.is_file() and p.stat().st_size
               for p in [folder/"assembly.json", *(folder/f for f in _FILES)])


def stored():
    result=[]
    for meta in sorted(root().glob("*/*/assembly.json")):
        try:
            if not meta.is_symlink() and _local(meta.parent):
                row=json.loads(meta.read_text())
                if isinstance(row,dict) and row.get("accession")==meta.parent.name and row.get("family")==meta.parent.parent.name:
                    result.append(row)
        except (OSError, ValueError):
            continue
    return result


def files(accession):
    if not re.fullmatch(r"GCF_\d{9}\.\d+",accession):
        raise ValueError("Invalid RefSeq accession")
    base=_FTP+"GCF/"+"/".join(accession[i:i+3] for i in (4,7,10))+"/"
    with urlopen(base,timeout=25) as resp:
        index=resp.read(2000000).decode()
    matches=re.findall('href="('+re.escape(accession)+r'_[A-Za-z0-9_+.%-]+)/"',index)
    if len(matches)!=1:raise ValueError("No unique assembly folder: "+accession)
    prefix=matches[0]
    folder=base+prefix+"/"
    with urlopen(folder+"md5checksums.txt",timeout=25) as resp:
        sums=dict((name,digest) for digest,name in re.findall(
            r"^([a-f0-9]{32})\s+\./(\S+)$",resp.read(5000000).decode(),re.M))
    result={}
    for suffix in _FILES:
        name=prefix+"_"+suffix
        if name not in sums:raise ValueError("Missing "+suffix+" for "+accession)
        result[suffix]=(folder+name,sums[name])
    return result


def fetch(row,cancel):
    family,accession=row["family"],row["accession"]
    if not re.fullmatch("[A-Za-z]+",family) or not re.fullmatch(r"GCF_\d{9}\.\d+",accession):
        raise ValueError("Invalid library entry")
    folder=root()/family/accession
    if folder.parent.is_symlink() or folder.is_symlink():raise ValueError("Unexpected link")
    if _local(folder):return
    if folder.exists():raise ValueError("Incomplete folder: "+str(folder))
    urls=files(accession)
    folder.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder.parent) as tmp:
        work=Path(tmp)
        for suffix,(url,checksum) in urls.items():
            if cancel.is_set():raise InterruptedError
            digest=md5(usedforsecurity=False)
            with urlopen(url,timeout=60) as src, (work/suffix).open("xb") as dst:
                while block:=src.read(1024*1024):
                    if cancel.is_set():raise InterruptedError
                    digest.update(block)
                    dst.write(block)
            if digest.hexdigest()!=checksum or not (work/suffix).stat().st_size:
                raise ValueError("Checksum mismatch: "+suffix)
        (work/"assembly.json").write_text(json.dumps({**row,"files":urls},indent=2))
        work.rename(folder)


def serve(emit):
    import threading
    cancel=threading.Event()
    available={}
    worker=None

    def run(action,data):
        nonlocal available
        failures=[]
        try:
            if action=="search":
                available={r["accession"]:r for r in lookup(data["family"])}
            elif action=="download":
                keys=list(dict.fromkeys(data["ids"]))
                for i,key in enumerate(keys,1):
                    if cancel.is_set():break
                    emit("genome_progress",{"text":f"{i}/{len(keys)}  {key}"})
                    try:fetch(available[key],cancel)
                    except InterruptedError:break
                    except (OSError, ValueError, KeyError) as exc:failures.append(f"{key} · {exc}")
            elif action=="local":
                available={r["accession"]:r for r in stored()}
        except Exception as exc:
            failures.append(str(exc))
        rows=[]
        for row in available.values():
            folder=root()/row["family"]/row["accession"]
            rows.append({**row,"local":_local(folder),"path":str(folder)})
        emit("genome_library",{"items":rows,"root":str(root()),"error":"\n".join(failures[:6]),"cancelled":cancel.is_set()})

    def handle(data):
        nonlocal worker
        if data["action"]=="cancel":
            cancel.set()
        elif worker is None or not worker.is_alive():
            cancel.clear()
            worker=threading.Thread(target=run,args=(data["action"],data),daemon=True)
            worker.start()
    return handle


def preview(family):
    entries=lookup(family)
    for entry in entries:
        entry["local"]=_local(root()/entry["family"]/entry["accession"])
    return json.dumps({"count":len(entries),"assemblies":entries,
                       "scope":"annotated RefSeq reference assemblies only"},ensure_ascii=False)


def add_parser(sp):
    p=sp.add_parser("genome-library",help="Cache selected plant RefSeq assemblies, proteins and GFF3")
    p.add_argument("--family",required=True,help="Plant family scientific name or NCBI family taxon ID")
    p.add_argument("--accession",required=True,action="append",help="Exact versioned RefSeq accession. Repeat for a batch.")
    p.add_argument("-o","--output",required=True,help="New workspace JSON inventory with local paths")
    p.set_defaults(func=download)
    return p


def download(args):
    import threading
    dest=Path(args.output).resolve()
    if dest.exists() or not dest.is_relative_to(Path.cwd().resolve()):
        raise ValueError("Choose a new workspace inventory path")
    index={r["accession"]:r for r in lookup(args.family)}
    ids=list(dict.fromkeys(args.accession))
    if not ids or any(k not in index for k in ids):
        raise ValueError("Assembly unavailable in this family. Refresh the NCBI reference list.")
    selected=[index[k] for k in ids]
    cancel=threading.Event()
    records=[]
    for i,row in enumerate(selected,1):
        print(f"{i}/{len(ids)} {row['accession']} {row['species']}",flush=True)
        fetch(row,cancel)
        folder=root()/row["family"]/row["accession"]
        records.append({**row,"paths":{f:str(folder/f) for f in _FILES}})
    dest.parent.mkdir(exist_ok=True,parents=True)
    with dest.open("x",encoding="utf8") as out:
        json.dump(records,out,ensure_ascii=False,indent=2)
