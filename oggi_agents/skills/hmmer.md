---
skill_id: hmmer
version: "1.0"
status: formal
supported_action_units:
  - candidate_profile_search
canonical_action_units:
  - family_member_identification
legacy_action_unit_aliases:
  - profile_based_candidate_discovery
  - domain_hit_detection
method_roles:
  - profile_search
  - hmm_hit_detection
method_profile_tags:
  - family_member_identification.hmmer
  - profile_search
environment_profile: homology_cli
execution_surface: independent_cli
method_family: profile_search
implementation_phase: analysis_dag_v1_smoke
analysis_goal: Run HMMER hmmsearch to produce deterministic profile-hit evidence.
required_inputs:
  - protein_fasta
  - target_hmm
optional_inputs: []
accepted_formats:
  - fasta
  - hmm
wrapper: gfc_agent.tools.hmmer.run_hmmsearch
command_builder: gfc_agent.tools.hmmer.build_hmmsearch_command
parser: gfc_agent.tools.hmmer.parse_hmmer_domtblout
native_formats:
  - domtblout
normalized_outputs:
  - hmm_hits.tsv
outputs:
  - output_name: native_domtblout
    output_type: artifact
    schema_ref: null
    required: true
    source_class: deterministic_tool_evidence
    provenance: generated_by_hmmsearch
  - output_name: hmm_hits
    output_type: evidence_table
    schema_ref: normalized_hmm_hits_tsv
    required: true
    source_class: normalized_evidence
    provenance: parsed_from_native_domtblout
evidence_objects:
  - HmmHit
decision_layers_consumed: []
decision_layers_modified: []
resource_limits:
  threads_default: 1
  memory_gb_default: 1
tool_requirements:
  - hmmsearch
runtime_environment:
  mode: selectable
  supported_modes:
    - current_process_path
    - conda_env
  default_mode: conda_env
  conda_env_name: gfa-agent
  required_executables:
    - hmmsearch
  required_python_packages: []
  required_r_packages: []
  required_java_packages: []
  install:
    conda:
      - bioconda::hmmer
    pip: []
    r: []
    manual: []
  smoke_test:
    command: hmmsearch -h
    expected_exit_code: 0
qa_checks:
  - native_domtblout_exists
  - hmm_hits_tsv_has_header
  - command_log_records_hmmsearch_argv
failure_modes:
  - hmmsearch_missing
  - invalid_hmm_profile
  - invalid_protein_fasta
  - empty_hit_table
paper_concordance_behavior: evidence_generation_only
preferred_when:
  - target_hmm_available
skip_when:
  - no_profile_model_available
---

# HMMER candidate_profile_search contract

该合同是 `AnalysisDAG` V1 的第一个 formal runtime `SkillContract`。它只覆盖
`candidate_profile_search` 的 `hmmsearch` 路径，输出 profile-hit evidence，不做
最终成员判定。
