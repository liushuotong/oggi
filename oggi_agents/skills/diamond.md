---
skill_id: diamond
version: "1.0"
status: formal
supported_action_units:
  - candidate_similarity_search
  - similarity_based_candidate_discovery
canonical_action_units:
  - family_member_identification
legacy_action_unit_aliases:
  - candidate_similarity_search
  - similarity_based_candidate_discovery
method_roles:
  - similarity_search
  - blastp_candidate_discovery
method_profile_tags:
  - family_member_identification.diamond
  - similarity_search
environment_profile: homology_cli
execution_surface: independent_cli
method_family: similarity_search
implementation_phase: canonical_phase_4_7
analysis_goal: Run DIAMOND blastp to produce deterministic similarity evidence for candidate family members.
required_inputs:
  - protein_fasta
  - reference_protein_fasta
optional_inputs: []
accepted_formats:
  - fasta
wrapper: gfa_agent.agents.executor._run_diamond_smoke
command_builder: diamond makedb and diamond blastp
parser: gfa_agent.agents.executor._write_candidate_family_sequence_outputs
native_formats:
  - blast_tabular
normalized_outputs:
  - diamond_hits.tsv
  - candidate_family_assignments.tsv
  - family_member_sequences.fa
outputs:
  - output_name: blastp_hits
    output_type: evidence_table
    schema_ref: diamond_blastp_outfmt6
    required: true
    source_class: deterministic_tool_evidence
    provenance: generated_by_diamond_blastp
  - output_name: candidate_family_assignments
    output_type: evidence_table
    schema_ref: candidate_family_assignments_tsv
    required: true
    source_class: normalized_evidence
    provenance: parsed_from_diamond_hits
  - output_name: family_member_sequences
    output_type: artifact
    schema_ref: family_member_fasta
    required: true
    source_class: normalized_evidence
    provenance: extracted_from_query_protein_fasta
evidence_objects:
  - SimilarityHit
decision_layers_consumed: []
decision_layers_modified: []
resource_limits:
  threads_default: 1
  memory_gb_default: 2
tool_requirements:
  - diamond
runtime_environment:
  mode: selectable
  supported_modes:
    - current_process_path
    - conda_env
  default_mode: conda_env
  conda_env_name: gfa-agent
  required_executables:
    - diamond
  required_python_packages: []
  required_r_packages: []
  required_java_packages: []
  install:
    conda:
      - bioconda::diamond
    pip: []
    r: []
    manual: []
  smoke_test:
    command: diamond version
    expected_exit_code: 0
qa_checks:
  - blastp_hits_exist
  - candidate_assignments_have_header
failure_modes:
  - diamond_missing
  - invalid_reference_protein_fasta
  - invalid_query_protein_fasta
paper_concordance_behavior: evidence_generation_only
preferred_when:
  - reference_protein_fasta_available
skip_when:
  - no_similarity_reference_available
---

# DIAMOND similarity candidate discovery contract

Canonical planners bind this method under `family_member_identification`; v1 and
legacy execution can still address `candidate_similarity_search` directly.
