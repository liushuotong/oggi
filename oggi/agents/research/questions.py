"""Select a scientific question before running analyses. A rejected topic cannot start drafting."""
import json
from ..llm import provider
from . import scoping

IDEAS = """Propose exactly three distinct scientific questions, not article titles or lists of methods.
Preserve the scale of the public topic. Derive at least one causal hypothesis by combining
independent observations across sources: what new constraint does one finding place on the other?
State an observable outcome that distinguishes them in independent cases. A local example is useful
only if it separates the explanations at the requested scale. Do not recycle a rejected central claim
with a narrower assay unless new evidence actually removes its fatal flaw. On a new batch, inspect
the additional abstracts and prior reviews, explicitly identify new evidence that changes the
premise, and abandon proposals with the same causal prediction and decisive test.
Identify a real explanatory conflict or unknown, the closest primary evidence, why the answer matters
even when negative, and an observation with opposing predictions. Do not turn tool limitations, an
incidental correlation, a data catalogue, or another species substituted into a published workflow
into a scientific contribution. Derive each question by connecting a known mechanism, a change that tests the mechanism, an observed
exception, the alternative it separates and a decisive test. When a literature map exists, put L identifiers
of the actual supporting sources in prior. Rank the strongest candidate first. Critique premises in the request. Rejected proposals must be replaced
or substantially narrowed, never cosmetically rephrased. Do not claim priority beyond the search.
Return JSON {"ideas":[{"id":"Q1","question":"...","gap":"...","prior":"paper or evidence ID and finding",
"alternative":"...","prediction":"...","falsifier":"...","unit":"independent unit",
"test":"decisive comparison, controls and confounding","requires":"available and missing inputs"}]}.
Use unique IDs Q1,Q2,Q3. Respond in the user's language."""

REVIEW = """Act as a skeptical scientific editor BEFORE data analysis. Audit each scientific question
independently of its presentation. A viable question must have scientific significance, a defensible
difference from the closest work, competing explanations with separating predictions, an independent
sampling unit, controls for confounding, and an executable decisive test using available inputs.
In question discovery, judge the scientific explanation separately from immediate readiness.
Require a credible route to decisive evidence, not a completed dataset. Reject a mismatch with the
scale of the original question. Check whether each source addresses the intended meaning.
Ask whether the measurement could distinguish the mechanisms or whether the result is guaranteed by
definition. Check for selection on outcomes, circularity, missing measurements, and pseudoreplication.
A generic association, descriptive inventory, or promise to resolve missing evidence later is not enough.
Reject every candidate if warranted. Never select the least bad option. For an empirical task a
bibliographic lead alone is not evidence of novelty. If the project explicitly asks only for exploration
or a review, judge the scoped contribution, still disclose missing validation. Return JSON only:
{"reviews":[{"id":"Q1","decision":"pass|revise|reject","significance":"...","prior_art":"...",
"discriminator":"...","feasibility":"...","fatal_flaw":"...","next_test":"..."}],
"selected":"Q1 or null","reason":"why this test will change what we know or why none qualify"}.
Include all three reviews. Only select a pass with no unresolved fatal flaw (use an empty string).
Write in the user's language."""


def parse(raw):
    try:
        obj=json.loads(provider.unwrap_json(raw))
        if isinstance(obj,dict):
            return obj
    except (ValueError,TypeError,AttributeError):
        pass
    return {}


def _rows(rows,fields):
    if not isinstance(rows,list) or len(rows)!=3:
        return False
    return (all(isinstance(r,dict) and isinstance(r.get("id"),str) and
                all(isinstance(r.get(f),str) and r[f].strip() for f in fields) for r in rows)
            and {r['id'] for r in rows}=={'Q1','Q2','Q3'})


def _unresolved(review):
    return str(review.get("fatal_flaw","missing")).strip().lower() not in ("","none","null","无")


def select(proposals,decision):
    ideas=proposals.get('ideas')
    reviews=decision.get('reviews')
    if not _rows(ideas,('question','gap','prior','alternative','prediction','falsifier','unit','test','requires')):
        return None
    if not _rows(reviews,('decision','significance','prior_art','discriminator','feasibility','next_test')):
        return None
    if not all(r['decision'] in ('pass','revise','reject') for r in reviews):
        return None
    selected=decision.get("selected")
    if not isinstance(decision.get('reason'),str) or not decision['reason'].strip():
        return None
    for r in reviews:
        if r["id"]==selected and r["decision"]=="pass" and not _unresolved(r):
            return next(p for p in ideas if p['id']==selected)
    return None


def audit(cycle,context):
    j=cycle.job
    if j.get('approved_question'):
        return j['approved_question']
    if 'science_audits' not in j:
        j['science_audits']=[]
    reviewers=list(range(1,len(cycle.routes))) or [0]
    maximum=j.get("question_batches") or (j.get("discovery") or {}).get("batches",2)
    for attempt in range(len(j['science_audits'])+1,maximum+1):
        if j.get('discovery'):
            j['round']=attempt
        cycle.check()
        if attempt>1 and j.get('surveys') and context.get('papers'):
            context=dict(context,papers=scoping.next_batch(cycle,j['surveys']['landscape']['papers'],attempt))
        stage=f"科学问题提案 {attempt}"
        raw=cycle.calls(stage,[0],IDEAS,dict(context,prior_screening=j['science_audits']))[0]
        proposed=parse(raw)
        cycle.event("选题审查",f"第 {attempt} 批 · "+("独立主审" if reviewers[0] else "同模型另一次审查"))
        challenge=scoping.research(cycle,j.get('public_query'),challenge=proposed) if proposed.get("ideas") else []
        packet=dict(context,candidates=proposed,independent_prior_art=challenge)
        decisions=[parse(x) for x in cycle.calls(f"科学问题审核 {attempt}",reviewers,REVIEW,packet)]
        accepted=select(proposed,decisions[0])
        if accepted and (j.get("discovery") or j.get("public_query") or context.get("papers")):
            import re
            ids={r['id'] for r in context.get("papers",[]) if r.get("excerpt") and r.get("relevance",{}).get("status")=="direct"}
            support=ids.intersection(re.findall(r"\bL[0-9]+\b",accepted["prior"]))
            if not support or not any(r.get('excerpt') and r['relevance']['status']=='direct' for r in challenge):
                accepted=None
                cycle.event("查新证据不足","未匹配有效摘要或反向检索未取得摘要，暂停采纳")
        if accepted:
            for other in decisions[1:]:
                for review in other.get('reviews',[]) if isinstance(other.get('reviews'),list) else []:
                    if (isinstance(review,dict) and review.get('id')==accepted['id']
                            and (review.get('decision')=='reject' or _unresolved(review))):
                        accepted=None
                        break
                if accepted is None:
                    break
        verdict=dict(batch=attempt,candidates=proposed,reviews=decisions,selected=accepted)
        j['science_audits'].append(verdict)
        cycle.save(f'questions-{attempt}',json.dumps(verdict,ensure_ascii=False,indent=2),'json')
        lines=[f"# 科学问题审核 · 第 {attempt} 批"]
        for idea in proposed.get("ideas",[]) if isinstance(proposed.get("ideas"),list) else []:
            if not isinstance(idea,dict):
                continue
            lines.append(f"## {idea.get('id')}  {idea.get('question')}")
            for field in ("gap","prior","alternative","prediction","falsifier","unit","test","requires"):
                lines.append(str(idea.get(field,"")))
        for model,opinion in zip(reviewers,decisions):
            lines.extend(["## "+cycle.routes[model][0],str(opinion.get("reason","缺少有效评审"))])
            for r in opinion.get('reviews',[]) if isinstance(opinion.get('reviews'),list) else []:
                if isinstance(r,dict):
                    lines.append("### "+str(r.get('id'))+" · "+str(r.get('decision')))
                    lines.extend(str(r.get(k,'')) for k in ('significance','prior_art','discriminator','feasibility','fatal_flaw','next_test'))
        cycle.save(f'questions-{attempt}',"\n\n".join(lines),'md')
        if accepted:
            j["approved_question"]=accepted
            if context.get('papers'):
                j['approved_sources']=context['papers']
            cycle.event("科学问题通过",accepted["question"])
            return accepted
        cycle.event("本批选题未通过",str(decisions[0].get("reason","选题或评审内容不完整")))
    return None
