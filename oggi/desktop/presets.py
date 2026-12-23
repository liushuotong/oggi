"""Plant workflow presets shared with the desktop diagram."""
from ..agents.agents.family_design import validate

def template(tr):
    def step(key,zh,en,info,detail,*parents):
        return dict(id=key,title=tr(zh,en),detail=tr(info,detail),parents=list(parents))
    return [
        step("library","本地基因组库","Genome library","按科选择版本匹配的参考组装、蛋白和 GFF3。","Choose matched reference assemblies, proteins and GFF3 by family."),
        step("review","组装与注释检查","Assembly and annotation review","检查序列名、坐标范围、注释来源和异常记录。","Review sequence IDs, coordinates, provenance and exceptions.","library"),
        step("reduce","代表转录本","Representative transcripts","为每套组装配对解压后的基因组与 GFF3。用 reduce 生成蛋白、坐标和清单。","Pair uncompressed genome and GFF3 per assembly. Use reduce for proteins, coordinates and manifest.","review"),
        step("busco","BUSCO 完整性","BUSCO completeness","用同一谱系库评估代表蛋白，单独保存完整性报告。","Assess representative proteins with a consistent lineage dataset.","reduce"),
        step("annotation","已有功能注释","Existing annotations","核对蛋白编号及注释证据，保留原始 GO 和 KO。","Check protein IDs and annotation evidence. Preserve GO and KO assignments.","reduce"),
        step("go","植物 GO Slim","Plant GO Slim","汇总已有 GO 注释，保留未匹配条目。","Summarize existing GO annotations and keep unmatched terms.","annotation"),
        step("kegg","KEGG 编号汇总","KEGG KO summary","按 KO 汇总已有功能注释。","Summarize existing KO assignments.","annotation"),
        step("report","结果复核","Review results","区分组装缺失、注释缺失和真实差异，汇总需要复核的记录。","Distinguish assembly and annotation gaps from supported differences.","busco","go","kegg")
    ]


def remove(nodes,key):
    parents=next(n["parents"] for n in nodes if n["id"]==key)
    return [dict(n,parents=list(dict.fromkeys(p for old in n["parents"] for p in
                 (parents if old==key else [old])))) for n in nodes if n["id"]!=key]


def checked(nodes):
    return validate(dict(goal="",family="",species=[],inputs=[],questions=[],reply="draft",nodes=nodes))["nodes"]


