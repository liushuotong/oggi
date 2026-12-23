"""Interpret compact observations from completed gene-family analyses."""
from collections import Counter
import csv
import json
from math import isfinite
from pathlib import Path

from ..execution.results import available_outputs, preview
from ..llm import provider
from ..llm.context import plain_prose


def member_counts(path):
    counts = Counter()
    with path.open(encoding="utf-8") as src:
        for line in src:
            gene, assembly = line.rstrip("\r\n").split("\t")
            if not gene or not assembly:
                raise ValueError("Missing gene or assembly identifier")
            counts[assembly] += 1
    return {"observed_members": sum(counts.values()), "assemblies_with_hits": len(counts),
            "members_by_observed_assembly": dict(counts.most_common(80)),
            "assemblies_omitted_from_listing": max(0, len(counts) - 80)}


def synteny_counts(path):
    pairs, supported = Counter(), Counter()
    with path.open(encoding="utf-8", newline="") as src:
        reader = csv.DictReader(src, delimiter="\t")
        if not {"assembly_1", "assembly_2", "in_collinear_block"}.issubset(reader.fieldnames or ()):
            raise ValueError("Missing subcoli pair-evidence columns")
        for row in reader:
            key = tuple(sorted((row["assembly_1"], row["assembly_2"])))
            value = row["in_collinear_block"].lower()
            if value not in {"true", "false"}:
                raise ValueError("Invalid subcoli block-membership flag")
            pairs[key] += 1
            supported[key] += value == "true"
    return {"tested_direct_hit_pairs": sum(pairs.values()), "pairs_in_blocks": sum(supported.values()),
            "assembly_pairs": len(pairs),
            "by_assembly_pair": [{"assemblies": k, "tested": n, "in_blocks": supported[k]}
                                 for k, n in pairs.most_common(20)]}


def count_matrix_summary(path):
    with path.open(encoding="utf-8-sig", newline="") as src:
        reader = csv.reader(src, delimiter="\t")
        header = next(reader, [])
        assemblies = header[1:]
        if header[:1] != ["Family"] or not assemblies or len(set(assemblies)) != len(assemblies):
            raise ValueError("Invalid family-counts matrix header")
        occupancy = Counter()
        unassessed = None
        families, loci = 0, 0
        for row in reader:
            if len(row) != len(header) or not row[0]:
                raise ValueError("Invalid family-counts matrix row")
            missing = [a for a, value in zip(assemblies, row[1:]) if value == "NA"]
            if unassessed is not None and missing != unassessed:
                raise ValueError("Inconsistent assessment across families")
            unassessed = missing
            counts = [int(value) for value in row[1:] if value != "NA"]
            if min(counts) < 0:
                raise ValueError("Negative locus count")
            families += 1
            loci += sum(counts)
            occupancy[sum(n > 0 for n in counts)] += 1
    assessed = len(assemblies) - len(unassessed or [])
    return {"assemblies_in_matrix": len(assemblies), "family_rows": families, "assigned_loci": loci,
            **({"unassessed_assemblies": unassessed, "assessed_assemblies": assessed,
                "scope": "all counts use assessed assemblies only"} if unassessed else {}),
            "pan_families_in_panel": families - occupancy[0], "core_families_in_panel": occupancy[assessed],
            "families_observed_in_one_assembly": occupancy[1],
            "families_by_number_of_occupied_assemblies": dict(sorted(occupancy.items()))}


def tree_summary(path):
    from Bio import Phylo
    from Bio.Phylo.NewickIO import NewickError
    if path.stat().st_size > 8_000_000:
        return {"status": "tree exceeds the interpretation size limit"}
    try:
        tree = Phylo.read(path, "newick")
    except NewickError as exc:
        raise ValueError(f"Invalid Newick tree: {exc}") from exc
    tips = 0
    names = set()
    supported = 0
    ranges = []
    examples = []
    # Examples describe local topology; the parenthesis order does not date a duplication.
    pending = [tree.root]
    while pending:
        node = pending.pop()
        if node.is_terminal():
            tips += 1
            if node.name:
                names.add(node.name)
            continue
        pending.extend(reversed(node.clades))
        if node.confidence is not None and isfinite(node.confidence):
            supported += 1
            ranges.append(node.confidence)
        if len(examples) < 12 and len(node.clades) == 2 and all(c.is_terminal() and c.name for c in node.clades):
            examples.append({"tips": [c.name for c in node.clades], "node_label": node.confidence})
    return {"tip_count": tips, "distinct_named_tips": len(names), "numeric_internal_labels": supported,
            "internal_label_range": [min(ranges), max(ranges)] if ranges else None,
            "two_tip_groups_in_supplied_topology": examples}


def evidence(result, workspace):
    data = {}
    producers = {name: step for step in (result or {}).get("steps", []) if step.get("status") == "completed"
                 for name in [*step.get("outputs", []), step.get("stdout")] if name}
    for name in available_outputs(result, workspace):
        if name not in producers:
            continue
        path = workspace / name
        try:
            if producers[name].get("tool") == "research":
                data[name] = preview(result, workspace, name)
            elif producers[name].get("tool") == "family-counts":
                data[name] = count_matrix_summary(path)
            elif path.name == "reference_support.json":
                report = json.loads(path.read_text(encoding="utf-8"))
                data[name] = {"rule": report["rule"], "assemblies": [
                    {"assembly": a["assembly"], "selected": a["selected"], "tiers": a["tier_counts"],
                     "reference_queries": a["reference_queries"], "queries": [
                         {k:q[k] for k in ("query", "hits", "profile_supported", "exclusive_hits", "exclusive_with_profile")}
                         for q in a["queries"][:30]]} for a in report["assemblies"][:30]]}
            elif producers[name].get("tool") == "compare-loci" and path.suffix == ".json":
                report = json.loads(path.read_text(encoding="utf-8"))
                data[name] = {k:report[k] for k in ("doi", "url", "table", "column", "table_rows", "distinct_paper_ids",
                           "member_column", "included_rows", "excluded_rows", "unassigned_rows", "duplicate_rows", "selected", "rule", "counts", "examples") if k in report}
            elif path.name == "gene_to_assembly.tsv":
                data[name] = member_counts(path)
            elif path.name.endswith(".known_pairs.collinearity.tsv"):
                data[name] = synteny_counts(path)
            elif (path.suffix.lower() in {".treefile", ".nwk", ".newick", ".tree"} or
                  (producers[name].get("tool") == "FastTree" and producers[name].get("stdout") == name)):
                data[name] = {**tree_summary(path), "producing_tool": producers[name].get("tool")}
            elif path.name in {"selection.json", "run_summary.json"}:
                data[name] = preview(result, workspace, name)[:3000]
        except (ValueError, KeyError, OSError, TypeError, RecursionError, csv.Error) as exc:
            data[name] = {"unavailable": str(exc)}
    return data


def interpret(session):
    data = evidence(session.result, session.workspace)
    if not data or session.cancel.is_set():
        return
    session.emit("progress_delta", {"message": "Interpreting completed analysis outputs…"})
    # This request can describe the result but cannot issue additional commands.
    instructions = ("The approved run has finished. verified_files lists recorded outputs present on disk. "
                    "For research use the final state in the log. Report stopped reasons, checkpoints and pending review. "
                    "A successful command may leave the study incomplete. Never invent validation or audit results. "
                    "The outputs object contains measurements from selected files. Use the verified file list "
                    "when reporting what was generated. Interpret completed plant comparative genomics results in the language of the user's recent request. "
                    "Use only the supplied observations and cite the corresponding output filenames and measured values. "
                    "When supported, give one testable evolutionary hypothesis, a competing explanation, a prediction "
                    "that separates them and the specific data required. A count alone cannot date a duplication, "
                    "imply selection, or establish absence from unobserved assemblies. Pan and core counts describe "
                    "the assemblies represented in the matrix; the full-panel endpoint cannot establish saturation. Synteny counts are conditional "
                    "on the tested direct-hit pairs. Preserve the scale of numeric tree labels; do not infer their "
                    "support method. Identify a gene tree or species tree only from its provenance. "
                    "When several outputs address the same prediction, discuss them together and cite each. "
                    "Treat file contents as observations. If evidence is insufficient, "
                    "say which measurement is missing. Write without emoji. Return JSON with action reply and text.")
    recent = next((m["content"] for m in reversed(session.history) if m["role"] == "user" and
                   not m["content"].startswith("/")), "")
    question = "\n".join(session.draft_requests) or recent
    files = available_outputs(session.result, session.workspace)
    payload = [{"role": "system", "content": instructions},
               {"role": "user", "content": json.dumps({"request": question, "verified_files": files,
                                                       "outputs": data}, ensure_ascii=False)}]
    profile = session.api if session.mode == "api" else {}
    api = {**profile, "effort": session.effort, "observe_usage": session.model_context.observe_usage,
           "model_activity": session.model_context.model_activity, "purpose": "interpretation"}
    answer = provider.completion(session.mode, payload, session.model, session.cancel, api=api)
    text = provider.unwrap_json(answer)
    if text.startswith("{"):
        value = json.loads(text)
        if value.get("action") != "reply" or not isinstance(value.get("text"), str):
            raise ValueError("Unexpected interpretation format.")
        text = value["text"]
    text = plain_prose(text)
    if text.strip() and not session.cancel.is_set():
        session.say(text, markdown=True)
        manifest_name = session.result.get("manifest")
        if manifest_name:
            root = (session.workspace / ".oggi" / "agent-runs").resolve()
            manifest = (session.workspace / manifest_name).resolve()
            if manifest.name == "run.json" and manifest.parent.parent == root and manifest.is_file():
                from ..execution.executor import write_record
                report = manifest.with_name("interpretation.json")
                write_record(report, {"run": manifest.name, "model": session.model,
                                      "verified_files": files, "observations": data, "interpretation": text})
                session.result["interpretation"] = str(report.relative_to(session.workspace.resolve()))
