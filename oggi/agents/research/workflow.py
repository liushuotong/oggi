"""Immutable stage contracts. Native hosts can register their own workflows."""

from dataclasses import dataclass
from typing import Literal

Action = Literal["advance", "revise", "stop"]


@dataclass(frozen=True)
class Stage:
    name: str
    instruction: str
    required: tuple[str, ...]
    checkpoint: bool = False
    revise_to: str | None = None
    independent_from: str | None = None


@dataclass(frozen=True)
class Workflow:
    name: str
    stages: tuple[Stage, ...]

    def __post_init__(self):
        seen = set()
        if not self.name or not self.stages:
            raise ValueError("Missing workflow name or stages")
        for stage in self.stages:
            if not stage.name or stage.name in seen:
                raise ValueError("Stage names must be unique and nonempty")
            for target in (stage.revise_to, stage.independent_from):
                if target is not None and target not in seen:
                    raise ValueError("Revision and independence targets must be earlier stages")
            seen.add(stage.name)


standard_workflow = Workflow(
    "research-v1",
    (
        Stage(
            "scope",
            "Identify the closest prior work, evidence gaps, competing explanations and usable inputs. Cite sources or mark unknowns.",
            ("sources", "gap", "alternatives"),
        ),
        Stage(
            "design",
            "Define a falsifiable prediction, baseline, sampling unit, controls, primary endpoint, exclusion and stopping rules. Reserve independent evidence.",
            ("hypothesis", "baseline", "protocol", "validation_plan"),
        ),
        Stage(
            "experiment",
            "Execute the development protocol and baseline. Keep raw evidence, method version, settings and failures. Never inspect held-out outcomes.",
            ("method", "observations", "provenance"),
            checkpoint=True,
        ),
        Stage(
            "critique",
            "Check for confounding, leakage, failed controls and simpler explanations. Revise the design only using development evidence.",
            ("assessment", "risks"),
            revise_to="design",
            independent_from="experiment",
        ),
        Stage(
            "validate",
            "Apply the frozen design once to independent evidence. Record disagreements, uncertainty and negative findings. Never tune on this evidence.",
            ("method", "observations", "limitations", "provenance"),
            checkpoint=True,
        ),
        Stage(
            "draft",
            "Write a report with traceable claims, competing explanations, negative results and limitations. Refer to the experiment and validation by artifact ID.",
            ("report", "evidence_ids", "limitations"),
        ),
        Stage(
            "review",
            "Check claims against the cited artifacts, protocol, citations and reproducibility. Request textual revisions or stop for new research. Do not reopen validation.",
            ("assessment", "unresolved"),
            revise_to="draft",
            independent_from="draft",
        ),
    ),
)
