---
skill_id: iqtree-fasttree
version: '1.0'
status: formal
supported_action_units:
- phylogeny_inference
- family_phylogeny_inference
canonical_action_units:
- family_relationship_analysis
legacy_action_unit_aliases:
- phylogeny_inference
- family_phylogeny_inference
method_roles:
- phylogeny_inference
- tree_support_parsing
method_profile_tags:
- family_relationship_analysis.default
- family_relationship_analysis.mafft_fasttree_iqtree
environment_profile: phylogeny_cli
execution_surface: independent_cli
method_family: phylogeny_inference
implementation_phase: canonical_phase_4_7
analysis_goal: Infer family trees from MAFFT alignments using FastTree or IQ-TREE.
required_inputs:
- family_alignment
optional_inputs:
- family_alignment_manifest
- alignment_qc_metrics
accepted_formats:
- fasta
wrapper: gfa_agent.agents.executor._run_phylogeny_smoke
command_builder: FastTree or iqtree2
parser: gfa_agent.agents.executor._write_tree_input_qc
native_formats:
- newick
- iqtree
normalized_outputs:
- family_tree_manifest.tsv
- tree_input_qc.json
outputs:
- output_name: family_tree_manifest
  output_type: manifest
  schema_ref: family_tree_manifest_tsv
  required: true
  source_class: deterministic_tool_evidence
  provenance: generated_by_tree_builder
- output_name: tree
  output_type: artifact
  schema_ref: newick_tree
  required: true
  source_class: deterministic_tool_evidence
  provenance: generated_by_tree_builder
- output_name: tree_input_qc
  output_type: qc_record
  schema_ref: tree_input_qc_json
  required: true
  source_class: derived_evidence
  provenance: computed_from_family_alignments
evidence_objects:
- FamilyTree
decision_layers_consumed: []
decision_layers_modified: []
resource_limits:
  threads_default: 1
  memory_gb_default: 2
tool_requirements:
- iqtree2
- FastTree
runtime_environment:
  mode: selectable
  supported_modes:
  - current_process_path
  - conda_env
  default_mode: conda_env
  conda_env_name: gfa-agent
  required_executables:
  - FastTree
  - iqtree2
  required_python_packages: []
  required_r_packages: []
  required_java_packages: []
  install:
    conda:
    - bioconda::fasttree
    - bioconda::iqtree
    pip: []
    r: []
    manual: []
  smoke_test:
    command: FastTree -help
    expected_exit_code: 0
qa_checks:
- family_tree_manifest_exists
- tree_input_qc_exists
failure_modes:
- tree_builder_missing
- no_family_alignment
paper_concordance_behavior: evidence_generation_only
preferred_when:
- family_alignment_available
skip_when:
- no_alignment_available
---

# IQ-TREE/FastTree family classification contract

The executor currently chooses FastTree when available, otherwise IQ-TREE, and
records the selected runner in `tree_input_qc`.
