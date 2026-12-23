"""Public keyword search. Never forward conversation history or file contents."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
import re
from urllib.parse import urlencode, urlsplit, quote
from urllib.request import Request, build_opener

from . import literature
from ..agents.instructions import _PRIVATE
from ..llm.http_worker import _DirectEndpoint

OFFLINE = re.compile(r"不(?:要|用|许|需)?(?:再)?(?:联网|上网|搜索|检索)|禁止联网|仅用附件|只使用所附|离线|offline|no (?:web|search|internet)|do not (?:search|browse)",re.I)
ONLINE = re.compile(r"联网|上网|网页搜索|搜索文献|检索文献|查文献|web search|search (?:the )?web|search online",re.I)


def public_query(text):
    text=text.strip()
    if (not 1<=len(text)<=160 or not text.isprintable() or _PRIVATE.search(text)
            or re.search(r"[/\\@~]|\.(?:csv|tsv|xlsx?|json|txt|md|fa|py|pdf)\b|[a-zA-Z0-9_-]{32,}",text,re.I)):
        raise ValueError("只填写公开检索词，请移除文件名、路径、账号或凭据。")
    return text


def explicit(goal):
    if OFFLINE.search(goal):
        return ""
    match=re.search(r"(?:联网搜索|联网检索|网页搜索|检索词|文献检索|search terms|web search)\s*[:：]\s*([^，,；。;\n]+)",goal,re.I)
    return public_query(match[1]) if match else ""


def _fetch(url,headers=None):
    req=Request(url,headers={"User-Agent":"oggi/3 research literature client","Accept":"application/json",**(headers or {})})
    with build_opener(_DirectEndpoint).open(req,timeout=10) as res:
        return json.loads(res.read(2_000_000))


def _web(q):
    token=os.environ.get("BRAVE_SEARCH_API_KEY")
    if token:
        response=_fetch('https://api.search.brave.com/res/v1/web/search?'+urlencode(dict(q=q,count=5)),
                        {"X-Subscription-Token":token})
        for item in response.get("web",{}).get("results",[]):
            yield "Brave",item['title'],item["url"],item.get("description","")
    else:
        lang="zh" if re.search(r"[\u4e00-\u9fff]",q) else "en"
        host=f"https://{lang}.wikipedia.org"
        response=_fetch(host+'/w/api.php?'+urlencode(dict(action="query",list="search",srsearch=q,srlimit=5,format="json")))
        for item in response["query"]["search"]:
            yield "Wikipedia",item["title"],host+"/wiki/"+quote(item["title"].replace(" ","_")),item.get("snippet","")


def search(query):
    q=public_query(query)
    result=dict(query=q,papers=[],pages=[],errors=[])
    with ThreadPoolExecutor(max_workers=2) as pool:
        papers=pool.submit(literature.search,q,4)
        pages=pool.submit(lambda:list(_web(q)))
        try:
            for paper in papers.result():
                if re.fullmatch(r"10\.\d{4,9}/[-._;()/:A-Za-z0-9]+",paper['doi']):
                    result["papers"].append(paper)
        except (OSError,ValueError,KeyError,TypeError,AttributeError):
            result["errors"].append("学术检索不可用")
        try:
            for engine,title,url,description in pages.result():
                u=urlsplit(url)
                if u.scheme=="https" and u.hostname and not u.username and not u.password and not _PRIVATE.search(url):
                    result["pages"].append(dict(engine=engine,title=literature.clean(title)[:220],url=url,
                                                snippet=literature.clean(description)[:360]))
        except (OSError,ValueError,KeyError,TypeError,AttributeError):
            result["errors"].append("网页检索不可用")
    return result


def markdown(result):
    def link(title,url):
        text=re.sub(r"[\[\]<>\\]","",title)
        return f"- [{text}](<{quote(url,safe=':/?=&%+#;') }>)"
    rows=[]
    if result['papers']:
        rows.append("### 论文")
        rows.extend(link(p["title"],'https://doi.org/'+p["doi"]) for p in result["papers"])
    if result['pages']:
        rows.append("### 网页线索")
        rows.extend(link(p["title"],p['url']) for p in result["pages"])
    return "\n".join(rows+result["errors"]) or "未检索到结果。"
