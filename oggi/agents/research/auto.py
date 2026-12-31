"""Built-in workflow adapters. Files remain on the operator's node."""

import json
import sys
from pathlib import Path

from . import clients, experiment, fusion, integrity, literature
from . import evidence as evidence_module
from .engine import encode, require


def settings(filename):
    path = Path(filename).resolve()
    config = json.loads(path.read_text())
    config["root"] = (path.parent / config["root"]).resolve(strict=True)
    require(
        config["root"].is_dir() and config["author"]["model"] != config["reviewer"]["model"],
        "Choose distinct author and reviewer models and an existing data root",
    )
    require(
        config.get("full_text", "off") in ("off", "prefer", "required"), "Unknown evidence mode"
    )
    fusion.validate(config)
    return config


def dataset(config, name):
    require(
        isinstance(name, str) and not Path(name).is_absolute(),
        "Supply a path relative to the approved data directory",
    )
    path = (config["root"] / name).resolve(strict=True)
    require(path.is_relative_to(config["root"]), "Data path outside approved root")
    return path


def stage_result(packet, cfg, meter):
    trace = {}
    reply = _stage_result(packet, cfg, meter, trace)
    result = reply["result"]
    result.pop("_fusion", None)
    if trace:
        result["_fusion"] = trace
    return reply


def measured_results(record, metric):
    """Add absolute primary scores to the paired differences without revealing unit IDs."""
    from statistics import mean
    primary = {}
    for method, values in record["scores"].items():
        item = {"n": len(values), metric: mean(values.values())}
        if metric == "accuracy":
            item["correct"] = sum(values.values())
        primary[method] = item
    return dict(record["_evaluation"], primary=primary, secondary=record.get("secondary", {}))


def draft_metrics(get, keys):
    """The same observed values are used by the author, renderer and independent audit."""
    validation = get("validate")
    metric = validation["statistics"]["metric"]
    return dict(
        development=measured_results(get("experiment"), metric),
        ablation=measured_results(get("ablation"), metric),
        validation=dict(validation["statistics"], primary=measured_results(validation, metric)["primary"]),
        validation_controls=validation.get("controls"),
        supplement=get("supplement") if "supplement" in keys else None,
    )


def _stage_result(packet, cfg, meter, trace):
    name = packet["stage"]
    question = packet["question"]
    inputs = packet["inputs"]
    if "settings_digest" in inputs:
        require(inputs["settings_digest"] == integrity.digest({k: v for k, v in cfg.items() if k != "root"}),
                "Study settings changed. Restore the reviewed configuration before continuing.")
    meta, rows = experiment.read_table(dataset(cfg, inputs["data"]))
    require(meta["snapshot"] == inputs["snapshot"], "Input changed after submission")
    keys = {r["stage"]: r["id"] for r in packet["history"]}

    def get(n):
        return {k: v for k, v in packet["artifacts"][keys[n]].items() if k not in ("_fusion","_metric_template")}

    def ask(role, instruction, **fields):
        context = dict(question=question, **fields)
        if fusion.enabled(cfg, name):
            return fusion.reason(cfg, name, instruction, context, meter, trace)
        content, usage = clients.invoke(cfg[role], instruction, context)
        meter.update(usage)
        require(content, "Client did not return JSON")
        return content

    if name == "scope":
        query = inputs.get("query") or question
        refs = literature.search(query) if cfg.get("search") else inputs.get("references", [])
        refs = evidence_module.enrich(refs, cfg, query)
        require(refs, "No literature retrieved. Inspect query or supply verified DOI metadata.")
        answer = ask(
            "author",
            "Select relevant DOI strings from the supplied search results only, discard unrelated hits. Metadata is not full text. Choose one or two references. Identify the question, a testable evidence gap and alternative explanation. Return {sources:[doi,...],gap:string,alternatives:string,target:one exact column name,features:[exact numeric column names],metric:'mae' or 'accuracy',controls:string}. Use mae for numeric prediction and accuracy for class labels. Never use target proxies or IDs. If the question cannot be evaluated as prediction from independent rows, return {reason:string}.",
            table=meta,
            papers=refs,
        )
        if answer.get("reason"):
            return {"action": "stop", "result": {"reason": answer["reason"]}}
        selected = [x for x in refs if x["doi"] in answer["sources"]]
        require(
            selected and len(selected) == len(answer["sources"]) <= 2,
            "Missing or unrecognized source",
        )
        experiment.design(answer, meta, cfg["seed"])
        answer["proposed_controls"] = answer["controls"]
        answer["controls"] = (
            "Fixed split by independent row. Constant training mean for MAE or majority class for accuracy. Candidate-specific ablation on development units. No fitting to validation."
        )
        answer["papers"] = selected
        return {"result": answer}
    scope = get("scope")
    if name == "protocol":
        return {"result": experiment.design(scope, meta, cfg["seed"])}
    protocol = get("protocol")
    public = {k: protocol[k] for k in ("metric", "target", "features")}
    public["controls"] = (
        "Actual design: constant training mean for MAE or majority class for accuracy. Single disjoint row split and component ablation. No cross-validation."
    )
    public["split_sizes"] = {"train": len(protocol["train"]),
                             **{k: len(v) for k, v in protocol["splits"].items()}}
    public["sampling"] = "Seeded random row split without stratification. Independence assumed, not verified."
    if protocol["metric"] == "accuracy":
        from collections import Counter
        train = Counter(rows[int(i)][protocol["target"]] for i in protocol["train"])
        public["constant_rule"] = (
            "Always predict the most common class in training. Its frequency in a separate split "
            "may be below the reciprocal of the number of classes."
        )
        public["training_class_counts_descending"] = sorted(train.values(), reverse=True)
    public["evaluation_rule"] = (
        "A positive gain favors the row method over its named reference. For ablation, "
        "the row is the reduced method and the reference is the full method. "
        "A zero gain means no observed difference in mean score, not equivalence. "
        "Use only pilot and development for selection. Internal validation is accessed once."
    )
    if name == "ideas":
        prior = get("ideas")["candidates"] if "ideas" in keys else []
        incumbent = packet.get("winner")
        candidates = [x for x in prior if x["id"] == incumbent]
        novelty = cfg.get("full_text", "off") != "off"
        answer = ask(
            "author",
            "Design "
            + str(2 - len(candidates))
            + " NEW, distinct, general predictive methods for this question. Return {rationale:string,candidates:[{id:string,hypothesis:string,falsifier:string,code:string,ablation:string,removed:string}]}. Use unique short IDs. Both code and ablation are complete JS function EXPRESSIONS of form (X,y,Q)=>{...; return Q.map(...)}. X and Q are arrays of arrays of numbers in feature order, y numeric for mae, string labels for accuracy. Return a flat array of finite numerical predictions for mae or exact training strings for accuracy. Use ES2020 QuickJS without imports, Date, Math.random, tools or comments. Deterministic from training data only. No constants tied to benchmark, row position, or known dataset values. Each ablation must remove one component, still predict, and differ from code. Explain the component under removed. Keep each function below 3500 characters. Address feedback when provided."
            + (
                " Each candidate MUST have prior_work:{doi,locator,difference}. Copy doi and locator verbatim from ONE of these permitted JSON pairs: "
                + encode(evidence_module.citation_options(scope["papers"]))
                + '. For locator "metadata", rely on title and available abstract only. No section numbers or inferred findings. Use difference to state the limits of comparison. Never claim global novelty.'
                if novelty
                else ""
            ),
            literature=scope["papers"] if novelty else [],
            protocol=public,
            scope=scope["gap"],
            previous=prior,
            prior_error=get("ideas").get("engineering_error") if "ideas" in keys else None,
            development=measured_results(get("experiment"), protocol["metric"]) if "experiment" in keys else None,
            feedback={k: get(k) for k in ("critique", "freeze") if k in keys},
            screening=get("pilot")["_evaluation"] if "pilot" in keys else None,
        )
        require(
            len(answer["candidates"]) == 2 - len(candidates),
            "Expected exactly two candidates including incumbent",
        )
        for c in answer["candidates"]:
            if novelty:
                evidence_module.check_comparison(c, scope["papers"])
            require(c["code"] != c["ablation"] and c["removed"], "Missing ablation")
        answer["candidates"] = candidates + answer["candidates"]
        # Validate the generated programs using training-only examples before scoring.
        probe = dict(protocol, splits={"preflight": protocol["train"][:4]})
        try:
            for candidate in answer["candidates"]:
                experiment.evaluate(
                    rows,
                    probe,
                    "preflight",
                    {"main": candidate["code"], "removed": candidate["ablation"]},
                )
        except Exception as error:
            answer["engineering_error"] = (
                f"{type(error).__name__} while checking candidate implementation on training rows. Check dimensionality, return type, syntax and runtime."
            )
        return {"result": answer}
    return finish(packet, cfg, rows, keys, get, ask, public)


def finish(packet, cfg, rows, keys, get, ask, public):
    name = packet["stage"]
    protocol = get("protocol")
    arms = {x["id"]: x for x in get("ideas")["candidates"]}
    default = experiment.MEAN if protocol["metric"] == "mae" else experiment.MODE
    winner = packet.get("winner")

    def codes(registered):
        return {k: default if k == "constant" else arms[k]["code"] for k in registered}

    def measured(*args, **kwargs):
        return experiment.evaluate(rows, protocol, *args, **kwargs)

    def local(result, action="advance"):
        return {"result": result, "action": action, "usage": {"cost_usd": 0}}

    if name in ("pilot", "experiment"):
        result = measured(
            "pilot" if name == "pilot" else "development", codes(["constant", *packet["arms"]])
        )
        if name == "experiment":
            result["controls"] = experiment.controls(rows, protocol, "development")
        return local(result)
    if name == "critique":
        result = ask(
            "reviewer",
            "Independently assess the design and candidate mechanisms. Return {assessment:string,risks:string,decision:'advance' or 'revise'}. Request revision for a concrete scientific flaw, not to tune a score. Never tune on benchmark values. The results.primary table uses the registered metric. Secondary statistics are diagnostics. Ablation is the next stage after critique. No holdout results are available.",
            methods=list(arms.values()),
            protocol=public,
            results=measured_results(get("experiment"), protocol["metric"]),
            controls=get("experiment").get("controls", {}),
            sources=get("scope")["papers"],
        )
        require(result.get("decision") in ("advance", "revise"), "Expected reviewer decision")
        return {"result": result, "action": result["decision"]}
    selected = arms[winner]
    if name == "ablation":
        variant = "removed_" + winner
        res = measured("development", {winner: selected["code"], variant: selected["ablation"]})
        return local(dict(res, components={variant: selected["removed"]}))
    if name == "freeze":
        import statistics

        public["development_means"] = {
            k: statistics.mean(v.values()) for k, v in get("experiment")["scores"].items()
        }
        result = ask(
            "reviewer",
            "Check for leakage and whether the proposed ablation isolates its stated component. A null ablation effect is an admissible negative result. Diagnostic controls are listed separately and are not used for selection. Judge adequacy for the question, not whether a proposed component wins. Return {rationale:string,limitations:string,decision:'advance' or 'revise'}. Do not optimize on individual cases.",
            method=selected,
            protocol=public,
            ablation=measured_results(get("ablation"), protocol["metric"]),
            development_controls=get("experiment").get("controls", {}),
        )
        require(result.get("decision") in ("advance", "revise"), "Expected freeze decision")
        return {"result": dict(result, winner=winner), "action": result["decision"]}
    if name == "validate":
        result = measured("validation", codes(["constant", winner]))
        stats = experiment.summary(result["scores"], "constant", winner, protocol["metric"])
        return local(
            dict(
                result,
                statistics=stats,
                controls=experiment.controls(rows, protocol, "validation"),
                limitations="Internal row holdout, not an independent cohort. Paired bootstrap assumes independent units.",
            )
        )
    evidence = [
        "scope",
        "protocol",
        "ideas",
        "pilot",
        "experiment",
        "critique",
        "ablation",
        "freeze",
        "validate",
    ]
    if "supplement" in keys:
        evidence.append("supplement")
    context = dict(
        selected=selected,
        protocol=public,
        scope=get("scope"),
        development_controls=get("experiment").get("controls", {}),
        limitations=get("validate")["limitations"],
        **draft_metrics(get, keys),
    )
    if name == "draft":
        record = ask(
            "author",
            "Write a concise research report as {report:string,limitations:string}. Distinguish held-out from development evidence, discuss simple explanations, ablation, uncertainty and generalizability. Baseline predicts the training mean or majority class. Only describe executed controls. Do not imply external or independent cohort validation. Avoid causal claims. Write only qualitative prose without digits, citations, IDs, placeholders or numerical values. The engine adds quantitative evidence. Address latest review.",
            **context,
            feedback={k: get(k) for k in ("review", "meta_review") if k in keys},
        )
        if not fusion.enabled(cfg,name):
            fusion.bind_draft(record,context)
        record["metric_bindings"] = integrity.digest(
            {
                "report": record["report"],
                "limitations": record["limitations"],
                "statistics": get("validate")["statistics"],
            }
        )
        return {"result": dict(record, evidence_ids=[keys[k] for k in evidence])}
    controls = {
        "shuffle": "Does the development advantage survive training-label permutation?",
        "half": "How sensitive is the development effect to halving training size?",
        "order": "Does reversing training order affect development performance?",
        "ablate": "How does the removed component compare with the constant control on development data?",
    }
    if name == "review":
        review_options = ("A supplement was already completed. Do not request another. "
                          "The only allowed decisions now are accept, revise, stop."
                          if "supplement" in keys else
                          "Request one development-only control: shuffle labels (shuffle), halve training (half), reverse training order (order) or compare the ablated method to the baseline (ablate).")
        result = ask(
            "reviewer",
            "Independently audit numbers and interpretation. Return {assessment:string,risks:string,decision:string}. Choose accept, revise or stop, or a permitted control. Revise means text only. Use stop for fatal flaws. Never suggest test-set tuning. " + review_options,
            **context,
            draft=get("draft"),
        )
        decision = result["decision"]
        require(decision in ("accept", "revise", "stop", *controls), "Unknown decision")
        if decision == "stop":
            return {"action": "stop", "result": {"reason": result["assessment"]}}
        if decision in controls:
            require("supplement" not in keys, "Control already performed")
        result["supplement"] = controls.get(decision)
        return {"action": "revise" if decision == "revise" else "advance", "result": result}
    if name == "supplement":
        kind = get("review")["decision"]
        require(kind in controls, "Unregistered control")
        train = protocol["train"]
        if kind == "half":
            train = train[: len(train) // 2]
        if kind == "order":
            train = train[::-1]
        methods = codes(["constant", winner])
        if kind == "ablate":
            methods[winner] = selected["ablation"]
        res = experiment.evaluate(
            rows, dict(protocol, train=train), "development", methods, shuffle=kind == "shuffle"
        )
        res["provenance"]["control"] = kind
        return local(
            {
                "question": get("review")["supplement"],
                "observations": experiment.summary(
                    res["scores"], "constant", winner, protocol["metric"]
                ),
                "provenance": res["provenance"],
            }
        )
    if name == "meta_review":
        require(get("review")["decision"] == "accept", "Independent signoff missing")
        verdict = ask(
            "reviewer",
            "Act as a fresh meta-reviewer. Reconcile the peer assessment and evidence with the claims. Use the actual executed controls; ideas suggested at scoping are not executed controls. Evaluate clarity and residual scientific uncertainty. Return {assessment:string,unresolved:string,decision:'accept' or 'revise' or 'stop'}. Request revision only to fix a concrete reporting error. For new validation needs stop.",
            **context,
            draft=get("draft"),
            peer=get("review"),
        )
        require(verdict["decision"] in ("accept", "revise", "stop"), "Invalid meta decision")
        if verdict["decision"] == "stop":
            return {"action": "stop", "result": {"reason": verdict["assessment"]}}
        return {
            "result": verdict,
            "action": "revise" if verdict["decision"] == "revise" else "advance",
        }
    if name == "audit":
        replay = measured("development", codes(get("experiment")["scores"]))
        checked = (
            all(
                literature.verify(x)
                and evidence_module.verify_record(
                    x, packet["inputs"].get("query") or packet["question"]
                )
                for x in get("scope")["papers"]
            )
            if cfg.get("search")
            else False
        )
        require(checked, "Online DOI verification incomplete; use operator audit")
        check = ask(
            "reviewer",
            "Final audit. Check material consistency between executable methods, the measured results and the draft. Reject unsupported claims. Return {notes:string,method_check:boolean}.",
            **context,
            draft=get("draft"),
            review=get("review"),
        )
        return {
            "result": dict(
                check,
                replay_scores=replay["scores"],
                protocol_check=protocol
                == experiment.design(
                    get("scope"),
                    experiment.read_table(dataset(cfg, packet["inputs"]["data"]))[0],
                    cfg["seed"],
                ),
                source_check=checked,
            )
        }
    raise ValueError("Unknown autonomous stage")


def adapters(config_path, cfg):
    from .discovery import discovery_workflow

    roles = {}
    for stage in discovery_workflow.stages:
        name = stage.name
        role = (
            "author"
            if name in ("scope", "ideas", "draft")
            else "reviewer"
            if name in ("critique", "review", "freeze", "meta_review", "audit")
            else None
        )
        client = role or "local"
        parallel = fusion.enabled(cfg, name)
        if parallel:
            client = "fusion"
        env_vars = {"HOME", "USER", "XDG_CONFIG_HOME"}
        specs = fusion.team(cfg, name) if parallel else [cfg[role]] if role else []
        for spec in specs:
            if spec["client"] == "api" and "profile" not in spec:
                env_vars.add(spec["url_env"])
                if "key_env" in spec:
                    env_vars.add(spec["key_env"])
        timeout = 480
        if parallel:
            import math

            timeout = 480 + 360 * math.ceil(
                (len(specs) - 1) / fusion.policy(cfg, name).get("max_parallel", 4)
            )
            if cfg.get("budget_usd") is None:
                timeout *= 2
        roles[name] = {
            "reserve_usd": fusion.reservation(cfg, name)
            if parallel
            else (cfg.get(role, {}).get("reserve_usd") if role else 0),
            "agent": client + "-" + name,
            "argv": ["{python}", "-m", "oggi.agents.research.auto", str(config_path)],
            "timeout": timeout,
            "env_vars": sorted(env_vars),
        }
    return roles


def launch(engine, config_path, question, data, request_id, query=None):
    cfg = settings(config_path)
    meta, _ = experiment.read_table(dataset(cfg, data))
    return engine.research_create(
        question,
        request_id,
        inputs={
            "data": data,
            "native": True,
            "settings_digest": integrity.digest({k: v for k, v in cfg.items() if k != "root"}),
            "execution": "managed",
            "snapshot": meta["snapshot"],
            "query": query,
            "references": cfg.get("references", []),
        },
        profile="discovery",
        checkpoints=cfg.get("checkpoints", True),
        max_revisions=cfg.get("max_revisions", 4),
        max_attempts=cfg.get("max_attempts", 48),
        prices=cfg.get("prices"),
        budget_usd=cfg.get("budget_usd"),
    )


def main():
    cfg = settings(sys.argv[1])
    meter = {}
    try:
        reply = stage_result(json.load(sys.stdin), cfg, meter)
        if not meter:
            meter["cost_usd"] = 0
    except Exception as error:
        reply = {
            "error": type(error).__name__,
            "detail": str(error)[:140] if isinstance(error, ValueError) else "",
        }
    print(encode(dict(reply, usage=meter)))


if __name__ == "__main__":
    main()
