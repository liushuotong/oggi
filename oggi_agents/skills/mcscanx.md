---
skill_id: mcscanx
version: '1.0'
status: draft
supported_action_units:
- segmental_duplication_synteny_analysis
- duplication_synteny_analysis
canonical_action_units:
- synteny_duplication_analysis
legacy_action_unit_aliases:
- segmental_duplication_synteny_analysis
- duplication_synteny_analysis
method_roles:
- synteny_analysis
- duplication_classification
method_profile_tags:
- synteny_duplication_analysis.mcscanx
- synteny_cli
environment_profile: synteny_cli
execution_surface: independent_cli
method_family: synteny_duplication_analysis
implementation_phase: canonical_phase_4_7_contract
analysis_goal: Run MCScanX-style synteny and duplication classification for candidate
  family loci when a formal runner is implemented.
required_inputs:
- gene_coordinate_table
- pairwise_similarity_table
- candidate_family_assignments
optional_inputs:
- genome_fasta
accepted_formats:
- tsv
- gff3
wrapper: mcscanx_runner_not_wired
command_builder: MCScanX
parser: mcscanx_parser_not_wired
native_formats:
- collinearity
normalized_outputs:
- duplication_events.tsv
- family_synteny_summary.tsv
outputs:
- output_name: duplication_events
  output_type: evidence_table
  schema_ref: duplication_events_tsv
  required: true
  source_class: deterministic_tool_evidence
  provenance: generated_by_mcscanx
- output_name: family_synteny_summary
  output_type: evidence_table
  schema_ref: family_synteny_summary_tsv
  required: true
  source_class: derived_evidence
  provenance: parsed_from_mcscanx_collinearity
evidence_objects:
- DuplicationEvent
decision_layers_consumed: []
decision_layers_modified: []
resource_limits:
  threads_default: 1
  memory_gb_default: 4
tool_requirements:
- MCScanX
- diamond
runtime_environment:
  mode: selectable
  supported_modes:
  - current_process_path
  - conda_env
  default_mode: conda_env
  conda_env_name: gfa-agent
  required_executables:
  - MCScanX
  - diamond
  required_python_packages: []
  required_r_packages: []
  required_java_packages: []
  install:
    conda:
    - bioconda::mcscanx
    - bioconda::diamond
    pip: []
    r: []
    manual: []
qa_checks:
- collinearity_file_exists
- duplication_events_have_scope
failure_modes:
- mcscanx_missing
- pairwise_similarity_missing
- coordinate_table_missing
paper_concordance_behavior: evidence_generation_only
preferred_when:
- genome_wide_coordinates_available
skip_when:
- no_gene_coordinates
---

# MCScanX genome context contract

This is a canonical-aware draft contract: preflight and SkillEnv can plan the
environment, while formal executor support remains scaffolded.
