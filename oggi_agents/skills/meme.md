---
skill_id: meme
version: '0.1'
status: draft
supported_action_units: []
canonical_action_units: []
legacy_action_unit_aliases: []
method_roles:
- draft_motif_tool
method_profile_tags:
- motif_cli
environment_profile: motif_cli
execution_surface: draft_tool
method_family: custom_tool
implementation_phase: user_scaffold
analysis_goal: Draft AnalysisSkill scaffold for meme; edit before formal use.
required_inputs: []
optional_inputs: []
accepted_formats: []
wrapper: custom.meme.wrapper_pending
command_builder: null
parser: custom.meme.parser_pending
native_formats: []
normalized_outputs: []
outputs: []
evidence_objects: []
decision_layers_consumed: []
decision_layers_modified: []
resource_limits:
  threads_default: 1
  memory_gb_default: 1
tool_requirements:
- meme
runtime_environment:
  mode: selectable
  supported_modes:
  - current_process_path
  - conda_env
  default_mode: conda_env
  conda_env_name: gfa-meme
  required_executables:
  - meme
  - fimo
  required_python_packages: []
  required_r_packages: []
  required_java_packages: []
  install:
    conda:
    - bioconda::meme
    pip: []
    r: []
    manual: []
  smoke_test:
    command: meme -version
    expected_exit_code: 0
qa_checks:
- tool_help_command_runs
failure_modes:
- tool_missing
paper_concordance_behavior: not_applicable
preferred_when: []
skip_when: []
---
# meme draft AnalysisSkill

This scaffold is intentionally draft and can be used for environment installation without an ActionUnit binding. Fill supported_action_units, input/output contracts, wrapper, parser, QA checks, and failure modes only when promoting it to formal AnalysisDAG execution.

When wiring this Skill into AnalysisDAG, classify it explicitly as `role: direct` only if it directly satisfies the target ActionUnit outputs. Use `role: assist` with an `assist_type` for visualization, sequence extraction, format conversion, package/provider detection, workflow orchestration, summary rendering, data integration, or runtime support.
