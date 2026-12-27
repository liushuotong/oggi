"""Figure inventory and multimodal inputs for explicitly selected research routes."""
import base64
import io
import json
import re
import xml.etree.ElementTree as ET
from urllib.parse import urlencode
from urllib.request import Request, build_opener
from ..llm.http_worker import _DirectEndpoint

EPMC="https://www.ebi.ac.uk/europepmc/webservices/rest/"
JOURNALS={
 "plant communications":("10.1016/j.xplc.","https://www.cell.com/plant-communications/authors"),
 "the plant journal":("10.1111/tpj.","https://onlinelibrary.wiley.com/page/journal/1365313x/homepage/ForAuthors.html")
}


def journal(goal):
    if re.search(r"\bplant comm(?:un(?:ications?)?)?\b",goal,re.I):
        return "Plant Communications"
    if re.search(r"\b(?:the )?plant journal\b|\bTPJ\b",goal,re.I):
        return "The Plant Journal"
    m=re.search(r"(?:目标期刊|投稿到|target journal)\s*[:：为是]?\s*([A-Za-z][A-Za-z& .-]{1,65})",goal,re.I)
    return m[1].strip() if m else ""


def _get(url,limit=8_000_000):
    req=Request(url,headers={"User-Agent":"oggi/3 research literature client"})
    with build_opener(_DirectEndpoint).open(req,timeout=16) as stream:
        b=stream.read(limit+1)
    if len(b)>limit:
        raise ValueError("Article asset too large")
    return b


def peers(name,terms,limit=4):
    if not name or not re.fullmatch(r"[A-Za-z][A-Za-z& .-]{1,65}",name):
        return []
    prefix=JOURNALS.get(name.casefold(),("",))[0]
    scope='DOI:'+prefix+'*' if prefix else f'JOURNAL:"{name}"'
    words=list(dict.fromkeys(re.findall(r"[a-zA-Z][a-zA-Z0-9-]{3,}",terms.lower())))[:10]
    if not words:
        return []
    query=scope+" AND OPEN_ACCESS:Y AND ("+" OR ".join("TITLE_ABS:"+w for w in words)+")"
    response=json.loads(_get(EPMC+"search?"+urlencode(dict(query=query,format="json",pageSize=80,resultType="lite"))))
    def score(row):
        title=row.get("title","").lower()
        return sum(w in title for w in words)
    records=[r for r in response["resultList"]["result"] if score(r) and r.get("doi") and r.get("pmcid")]
    return sorted(records,key=score,reverse=True)[:limit]


def article(pmc,raw=None):
    if not re.fullmatch(r"PMC\d+",pmc):
        raise ValueError("Invalid PMC identifier")
    raw=raw or _get(EPMC+pmc+"/fullTextXML")
    if b"<!ENTITY" in raw.upper():
        raise ValueError("Untrusted entities")
    root=ET.fromstring(raw,parser=ET.XMLParser(target=ET.TreeBuilder(insert_pis=True)))
    def text(el):
        return " ".join("".join(n for n in el.itertext() if not n.startswith("cloudpmc-")).split()) if el is not None else ""
    ids={i.get("pub-id-type"):i.text for i in root.findall(".//article-id")}
    if ids.get("pmcid",pmc)!=pmc:
        raise ValueError("Mismatched article")
    body=root.find("body")
    if body is None:
        raise ValueError("Missing article body")
    result=dict(pmc=pmc,doi=ids.get("doi",""),title=text(root.find(".//article-title")),
                abstract=text(root.find(".//abstract"))[:2400],figures=[],supplements=[],sections=[])
    for sec in body.iter("sec"):
        ps=" ".join(text(p) for p in sec.findall("p"))
        if ps:
            result["sections"].append(dict(title=text(sec.find("title")),text=ps))
    for fig in body.iter("fig"):
        image=None
        for g in fig.iter("graphic"):
            for i in g.iter(ET.ProcessingInstruction):
                m=re.fullmatch(r"cloudpmc-path (blobs/[a-z0-9]+/\d+/[a-z0-9]+/[\w.-]+\.(?:jpg|png|jpeg))",i.text or "",re.I)
                if m:
                    image="https://cdn.ncbi.nlm.nih.gov/pmc/"+m[1]
        if not image:
            for g in fig.iter("graphic"):
                name=g.get("{http://www.w3.org/1999/xlink}href","")
                if re.fullmatch(r"[\w.-]+\.(jpg|png|jpeg)",name,re.I):
                    image="https://pmc-oa-opendata.s3.amazonaws.com/"+pmc+".1/"+name
                    break
        result["figures"].append(dict(label=text(fig.find("label")) or fig.get("id"),caption=text(fig.find("caption")),url=image))
    for item in root.iter("supplementary-material"):
        for media in item.iter("media"):
            file=media.get("{http://www.w3.org/1999/xlink}href","")
            if re.fullmatch(r"[\w.-]+\.pdf",file,re.I) and file not in result["supplements"] and not re.search(r"article plus|full article",text(item.find("caption")),re.I):
                result["supplements"].append(file)
    return result


def page_images(raw):
    import pypdfium2 as pdfium
    with pdfium.PdfDocument(raw) as doc:
        if len(doc)>80:
            raise ValueError("PDF exceeds 80 pages")
        for idx in range(len(doc)):
            page=doc[idx]
            try:
                scale=1500/max(page.get_size())
                img=page.render(scale=scale).to_pil().convert("RGB")
                buf=io.BytesIO()
                img.save(buf,format="JPEG",quality=90)
                yield idx+1,buf.getvalue()
            finally:
                page.close()


def assets(paper,include_supplement=False):
    for item in paper["figures"]:
        try:
            data=_get(item["url"]) if item['url'] else None
        except (OSError,ValueError):
            data=None
        yield item["label"],item["caption"],data
    if include_supplement:
        for filename in paper["supplements"]:
            try:
                raw=_get(f"https://pmc-oa-opendata.s3.amazonaws.com/{paper['pmc']}.1/{filename}",32_000_000)
                for n,b in page_images(raw):
                    yield f"{filename} p.{n}","Supplementary page",b
            except (ImportError,OSError,RuntimeError,ValueError):
                yield filename,"Supplement unavailable",None


def thumbnail(data):
    from PIL import Image
    with Image.open(io.BytesIO(data)) as source:
        if source.width*source.height>42000000:
            raise ValueError("Image exceeds size limit")
        source.thumbnail((1560,1560))
        out=io.BytesIO()
        source.convert("RGB").save(out,"JPEG",quality=91)
        return base64.b64encode(out.getvalue()).decode("ascii")


_DEEPSEEK_VISION = {"deepseek-flash", "deepseek-v4-flash", "deepseek-v4-flash-vision-exp"}


def route_type(route):
    _,mode,model,api=route
    if mode=="chatgpt":
        return "responses"
    if mode=="api" and not re.search(r"embedding|rerank",model,re.I):
        provider=api.get("provider")
        # The managed DeepSeek route uses Chat Completions, not the pi-ai adapter.
        # The official Flash aliases share the current vision model. Pro is text-only.
        if provider=="pi:deepseek" or "deepseek" in model.lower():
            if model.rsplit("/",1)[-1].lower() not in _DEEPSEEK_VISION:
                return None
            if provider=="pi:deepseek":
                return "openai"
        if provider in ("openai","responses","anthropic"):
            return provider
    return None


def message(route,text,images,*,media_type="image/jpeg"):
    kind=route_type(route)
    if not kind:
        raise ValueError("No image input route")
    content=[dict(type="input_text" if kind=="responses" else "text",text=text)]
    for b64 in images:
        url=f"data:{media_type};base64,"+b64
        if kind=="responses":
            content.append(dict(type="input_image",image_url=url))
        elif kind=="anthropic":
            content.append(dict(type="image",source=dict(type="base64",media_type=media_type,data=b64)))
        else:
            content.append(dict(type="image_url",image_url={"url":url}))
    return content


def identify(goal,history):
    """Resolve only references explicitly named by the user, never DOIs from a model."""
    if not re.search(r"例文|范文|参考论文|参考文章|仿照|读图|参照|参考文献|reference (?:article|paper)|example paper|PMC\d+|10\.\d{4,9}/",goal,re.I):
        return ""
    for text in [goal]+[m.get("content","") for m in reversed(history) if m.get("role")=="user"]:
        m=re.search(r"PMC\d+|10\.\d{4,9}/[-._;()/:A-Za-z0-9]+",text,re.I)
        if m:
            return m[0].rstrip('.,;')
    return ""


def resolve(identifier):
    if identifier.upper().startswith("PMC"):
        return article(identifier.upper())
    q=urlencode(dict(query='DOI:"'+identifier+'"',format="json"))
    records=json.loads(_get(EPMC+"search?"+q))["resultList"]["result"]
    for hit in records:
        if hit.get('pmcid') and hit.get('doi','').lower()==identifier.lower():
            data=article(hit['pmcid'])
            if data['doi'].lower()==identifier.lower():
                return data
    raise ValueError("No accessible article")


def guidelines(name):
    from html import unescape
    url=JOURNALS.get(name.lower(),("",""))[1]
    status=dict(journal=name,url=url,verified=False,excerpts=[])
    if not url:
        return status
    try:
        html=_get(url,3_000_000).decode("utf-8","ignore")
    except (OSError,ValueError):
        return status
    if name.casefold() not in html.casefold():
        return status
    blocks=re.split(r'</(?:li|p|h[1-6])>',html,flags=re.I)
    for block in blocks:
        text=" ".join(unescape(re.sub(r'<[^>]*>'," ",block)).split())
        if 20<len(text)<2000 and re.search(r'figure|panels|artwork|diagram|illustration',text,re.I):
            status['excerpts'].append(text[:650])
            if len(status['excerpts'])>=6:
                break
    status["verified"]=bool(status['excerpts'])
    return status
