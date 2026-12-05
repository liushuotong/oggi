---
skill_id: mafft
version: '1.0'
status: formal
supported_action_units:
- family_multiple_sequence_alignment
- family_sequence_alignment
canonical_action_units:
- family_relationship_analysis
legacy_action_unit_aliases:
- family_multiple_sequence_alignment
- family_sequence_alignment
method_roles:
- multiple_sequence_alignment
method_profile_tags:
- family_relationship_analysis.default
- family_relationship_analysis.mafft_only
environment_profile: phylogeny_cli
execution_surface: independent_cli
method_family: multiple_sequence_alignment
implementation_phase: canonical_phase_4_7
analysis_goal: Align candidate family-member protein sequences with MAFFT before tree
  inference.
required_inputs:
- family_member_sequences
optional_inputs:
- family_member_sequences_dir
accepted_formats:
- fasta
wrapper: gfa_agent.agents.executor._run_mafft_smoke
command_builder: mafft --auto
parser: gfa_agent.agents.executor._write_alignment_qc_metrics
native_formats:
- fasta
normalized_outputs:
- family_alignment_manifest.tsv
- alignment_qc_metrics.tsv
outputs:
- output_name: family_alignment_manifest
  output_type: manifest
  schema_ref: family_alignment_manifest_tsv
  required: true
  source_class: deterministic_tool_evidence
  provenance: generated_by_mafft
- output_name: family_alignment
  output_type: artifact
  schema_ref: aligned_family_fasta
  required: true
  source_class: deterministic_tool_evidence
  provenance: generated_by_mafft
- output_name: alignment_qc_metrics
  output_type: qc_record
  schema_ref: alignment_qc_metrics_tsv
  required: true
  source_class: derived_evidence
  provenance: computed_from_family_alignments
evidence_objects:
- FamilyAlignment
decision_layers_consumed: []
decision_layers_modified: []
resource_limits:
  threads_default: 1
  memory_gb_default: 2
tool_requirements:
- mafft
runtime_environment:
  mode: selectable
  supported_modes:
  - current_process_path
  - conda_env
  default_mode: conda_env
  conda_env_name: gfa-agent
  required_executables:
  - mafft
  required_python_packages: []
  required_r_packages: []
  required_java_packages: []
  install:
    conda:
    - bioconda::mafft
    pip: []
    r: []
    manual: []
  smoke_test:
    command: mafft --version
    expected_exit_code: 0
qa_checks:
- family_alignment_manifest_exists
- alignment_qc_metrics_exists
failure_modes:
- mafft_missing
- no_family_member_sequences
paper_concordance_behavior: evidence_generation_only
preferred_when:
- family_member_sequences_available
skip_when:
- no_candidate_set_available
---

# MAFFT family classification contract

This contract is public through canonical `family_classification` and remains
callable through the legacy alignment ActionUnits.
