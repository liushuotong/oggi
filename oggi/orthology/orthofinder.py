import argparse
import glob
import os
import shutil
import subprocess
import sys
import re
import shlex
import uuid
import json
from pathlib import Path
from datetime import datetime
import pandas as pd

_FASTA_SUFFIXES = (".fa", ".faa", ".fasta", ".fas", ".pep")


def write_fasttree_config(path, executable=None, backend="auto", device=0):
    """Register an absolute GPU command using OrthoFinder 3's --config option."""
    if backend not in ("auto", "cpu", "cuda") or device < 0:
        raise ValueError("invalid FastTree GPU backend or device")
    found = shutil.which(executable or "fasttree_gpu")
    if not found:
        raise FileNotFoundError("fasttree_gpu executable not found: " + (executable or "fasttree_gpu"))
    command = [str(Path(found).resolve()), "-backend", backend, "-gpu-device", str(device)]
    config = {"fasttree_gpu": {"program_type": "tree",
                               "cmd_line": shlex.join(command) + ' INPUT > OUTPUT'}}
    Path(path).write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
    return str(Path(path).resolve())


def prepare_input_dir(pep_files, work_dir):
    os.makedirs(work_dir, exist_ok=True)
    names = []
    for f in pep_files:
        stem = os.path.splitext(os.path.basename(f))[0]
        if stem in names:
            raise ValueError("duplicate species name from %s" % f)
        names.append(stem)
        ext = os.path.splitext(f)[1] or ".fa"
        dst = os.path.join(work_dir, stem + ext)
        if os.path.abspath(f) != os.path.abspath(dst):
            shutil.copyfile(f, dst)
    if len(names) < 2:
        raise ValueError("OrthoFinder needs >= 2 proteomes")
    return work_dir


def find_results_dir(fasta_dir, output_dir=None):
    """Resolve one run only; never search unrelated working directories."""
    root = os.path.abspath(output_dir or fasta_dir)
    candidates = [root] + sorted(glob.glob(os.path.join(root, "Results_*")))
    candidates += sorted(glob.glob(os.path.join(root, "OrthoFinder", "Results_*")))
    matches = [d for d in candidates if any(
        os.path.isdir(os.path.join(d, sub)) for sub in
        ("Phylogenetic_Hierarchical_Orthogroups", "Orthogroups"))]
    matches = sorted(set(matches))
    if len(matches) == 1:
        return matches[0]
    if matches:
        raise ValueError("multiple runs found; specify the exact Results_* directory: "
                         + ", ".join(matches))
    raise FileNotFoundError("no OrthoFinder results found under %s" % root)


def _windows_fallback():
    return sys.platform == "win32" and shutil.which("orthofinder") is None


def run_orthofinder(fasta_dir, threads_blast=16, threads_analysis=16,
                    inflation=1.2, output_dir=None, results_name=None,
                    step="all", method="msa", search_program="diamond",
                    verbose=True, msa_program="famsa", tree_program="fasttree",
                    species_tree=None, split_hogs=False, fasttree=None, fasttree_backend="auto", gpu_device=0):
    if tree_program == "fasttree_gpu" and method != "msa":
        raise ValueError("fasttree_gpu requires --method msa")
    if step != "all":
        raise ValueError("use --step all: this wrapper requires a full analysis; "
                         "-og is not supported by the supplied OrthoFinder CLI")
    if threads_blast < 1 or threads_analysis < 1 or inflation <= 1:
        raise ValueError("threads must be positive and inflation must exceed 1")
    fasta_dir = os.path.abspath(fasta_dir)
    if not os.path.isdir(fasta_dir):
        raise FileNotFoundError("proteome directory not found: %s" % fasta_dir)
    proteomes = [f for f in os.listdir(fasta_dir)
                 if f.lower().endswith(_FASTA_SUFFIXES)
                 and os.path.isfile(os.path.join(fasta_dir, f))]
    if len(proteomes) < 2:
        raise ValueError("input directory must contain at least two proteome FASTA files")
    if species_tree and not os.path.isfile(species_tree):
        raise FileNotFoundError("species tree not found: %s" % species_tree)
    if output_dir is None:
        output_dir = os.path.join(os.path.dirname(fasta_dir),
                                 "OGGI_OrthoFinder_" + datetime.now().strftime("%Y%m%d_%H%M%S")
                                 + "_" + uuid.uuid4().hex[:8])
    output_dir = os.path.abspath(output_dir)
    if os.path.exists(output_dir):
        raise FileExistsError("output must be a NEW directory: %s; "
                              "use --results-dir to parse an existing run" % output_dir)
    if _windows_fallback():
        if (species_tree or split_hogs or results_name or method != "msa" or search_program != "diamond"
                or msa_program != "famsa" or tree_program != "fasttree" or fasttree or fasttree_backend != "auto"
                or gpu_device != 0 or inflation != 1.2):
            raise ValueError("These OrthoFinder options require the upstream executable. "
                             "The Windows fallback produces DIAMOND reciprocal-best-hit groups.")
        if not shutil.which("diamond"):
            raise FileNotFoundError("Install the Windows portable oggi bundle or add diamond.exe to PATH.")
        from .windows_rbh import run
        print("Windows backend: DIAMOND reciprocal-best-hit candidate groups (OG level).", flush=True)
        return run([Path(fasta_dir) / name for name in proteomes], output_dir, threads_blast)
    if shutil.which("orthofinder") is None:
        raise FileNotFoundError("orthofinder not in PATH")

    cmd = ["orthofinder", "-f", fasta_dir,
           "-t", str(threads_blast), "-a", str(threads_analysis),
           "-I", str(inflation)]
    if method:
        cmd += ["-M", method]
    if search_program:
        cmd += ["-S", search_program]
    if method == "msa":
        cmd += ["-A", msa_program, "-T", tree_program]
    if species_tree:
        cmd += ["-s", os.path.abspath(species_tree)]
    if split_hogs:
        cmd += ["-y"]
    if results_name:
        cmd += ["-n", results_name]
    if output_dir:
        cmd += ["-o", output_dir]
    if tree_program == "fasttree_gpu":
        config_path = write_fasttree_config(output_dir + ".fasttree_gpu.json", fasttree,
                                           fasttree_backend, gpu_device)
        cmd += ["--config", config_path]
    if verbose:
        print("input proteomes: %d" % len(proteomes), flush=True)
        print(shlex.join(cmd), flush=True)
    subprocess.run(cmd, check=True)
    return find_results_dir(fasta_dir, output_dir)


def _parse_wide_table(csv_path):
    df = pd.read_csv(csv_path, sep="\t")
    df = df.rename(columns={df.columns[0]: "ogg_cluster"})
    rows = []
    for col in df.columns[1:]:
        assembly = col
        for suf in _FASTA_SUFFIXES:
            if assembly.endswith(suf):
                assembly = assembly[: -len(suf)]
                break
        for og, genes in zip(df["ogg_cluster"], df[col]):
            if not isinstance(genes, str) or not genes.strip():
                continue
            for g in genes.split(","):
                g = g.strip()
                if g:
                    rows.append((g, og, assembly))
    long = pd.DataFrame(rows, columns=["gene_ID", "ogg_cluster", "assembly_ID"])
    long = long.sort_values(["ogg_cluster", "gene_ID"]).reset_index(drop=True)
    return long


def _validate_level(level):
    if level != "OG" and not re.fullmatch(r"N\d+", level):
        raise ValueError("level must be OG or a species-tree node such as N0 or N1")
    return level


def hog_source_files(results_dir, level):
    """Inputs for this node, in precedence order by format, also used for cache keys."""
    _validate_level(level)
    root = Path(results_dir)
    named = root / "Phylogenetic_Hierarchical_Orthogroups" / (level + ".tsv")
    wd = root / "WorkingDirectory"
    final = wd / "N0.ids.tsv"
    if named.is_file() or level != "N0" or not final.is_file():
        return [named]
    # The final-pass root table in 3.2; never use N0_mcl.ids.tsv (first pass).
    return [final, wd / "SequenceIDs.txt", wd / "SpeciesIDs.txt",
            root / "Orthogroups" / "Orthogroups.tsv"]


def available_hog_levels(results_dir):
    directory = Path(results_dir) / "Phylogenetic_Hierarchical_Orthogroups"
    levels = {p.stem for p in directory.glob("N*.tsv") if re.fullmatch(r"N\d+", p.stem)}
    if all(p.is_file() for p in hog_source_files(results_dir, "N0")):
        levels.add("N0")
    return sorted(levels, key=lambda node: int(node[1:]))


def _read_id_map(path):
    mapping = {}
    with path.open(encoding="utf-8-sig") as fh:
        for line in fh:
            if not line.strip() or line.startswith("#"):
                continue
            key, sep, label = line.rstrip("\r\n").partition(": ")
            if not sep or not label.strip() or key in mapping:
                raise ValueError(f"invalid or duplicate ID mapping {key!r} in {path}")
            mapping[key] = label.strip()
    return mapping


def _decode_root_ids(df, sources):
    """Resolve exact root memberships; only emit names verified in the published OG."""
    path, seq_path, sp_path, og_path = sources
    seq, species = _read_id_map(seq_path), _read_id_map(sp_path)
    named = pd.read_csv(og_path, sep="\t", dtype=str, keep_default_na=False)
    if "Orthogroup" not in named or named["Orthogroup"].duplicated().any():
        raise ValueError("invalid published Orthogroup column: " + str(og_path))
    named = named.set_index("Orthogroup")
    meta = {"HOG", "OG", "Gene Tree Parent Clade"}
    columns = [c for c in df if c not in meta]
    if not {"HOG", "OG"} <= set(df) or set(columns) != set(named.columns):
        raise ValueError("root HOG and published orthogroup columns disagree: " + str(path))

    # OrthoFinder 3.2 cleans names for its tables and may add a species prefix
    # or keep the full FASTA header when IDs collide. Only accept a spelling
    # that actually occurs in the same published OG and species column.
    def clean(text):
        return re.sub(r"""[\s\x00-\x1f\x7f-\x9f:;(),\[\]='"]""", "_", text)

    species = {k: re.sub(r"[*?<>|\\/]", "_", clean(Path(v).stem)) for k, v in species.items()}
    if len(set(species.values())) != len(species):
        raise ValueError("ambiguous species names in " + str(sp_path))
    for i, row in df.iterrows():
        og = row["OG"]
        if not row["HOG"].startswith("N0.HOG") or og not in named.index:
            raise ValueError(f"invalid root HOG or absent published OG: {row['HOG']}, {og}")
        for col in columns:
            if not row[col].strip():
                continue
            published = {x.strip() for x in named.at[og, col].split(",")}
            decoded = []
            for key in (x.strip() for x in row[col].split(",")):
                sp = key.partition("_")[0]
                if not re.fullmatch(r"\d+_\d+", key) or key not in seq or species.get(sp) != col:
                    raise ValueError(f"unmapped root sequence ID {key!r} in assembly {col!r}")
                labels = {clean(seq[key]), clean(seq[key].split()[0])}
                prefix = col.replace(".", "_") + "_"
                matches = published & (labels | {prefix + v for v in labels})
                if len(matches) != 1:
                    raise ValueError(f"no unique published name for {key!r} in {og}/{col}")
                decoded.append(matches.pop())
            df.at[i, col] = ", ".join(decoded)
    return df


def parse_hogs(results_dir, level="N0", detailed=False):
    _validate_level(level)
    if level == "OG":
        raise ValueError("use parse_orthogroups for OG")
    sources = hog_source_files(results_dir, level)
    p = str(sources[0])
    missing = [str(f) for f in sources if not f.is_file()]
    if missing and len(sources) > 1:
        raise FileNotFoundError("cannot decode final N0.ids.tsv without its companion files: " + ", ".join(missing))
    if missing:
        raise FileNotFoundError("%s.tsv not found under %s; available HOG levels: %s. "
                                "Copy the missing node file or explicitly select a present node; "
                                "different nodes are not interchangeable."
                                % (level, results_dir, ", ".join(available_hog_levels(results_dir)) or "none"))
    df = pd.read_csv(p, sep="\t", dtype=str, keep_default_na=False)
    if len(sources) > 1:
        df = _decode_root_ids(df, sources)
    if "HOG" not in df.columns or not ({"OG", "Orthogroup"} & set(df.columns)):
        raise ValueError("HOG table requires HOG and OG (or Orthogroup) columns: " + p)
    if df["HOG"].str.strip().eq("").any() or df["HOG"].duplicated().any():
        raise ValueError("empty or duplicate HOG identifiers: " + p)
    meta = {"HOG", "Orthogroup", "OG", "Gene Tree Parent Clade"}
    species_cols = [c for c in df.columns if c not in meta]
    assemblies = []
    for col in species_cols:
        assembly = col
        for suf in _FASTA_SUFFIXES:
            if assembly.endswith(suf):
                assembly = assembly[:-len(suf)]
                break
        assemblies.append(assembly)
    if len(set(assemblies)) != len(assemblies):
        raise ValueError("duplicate assembly columns after FASTA extension normalization: " + p)
    rows = []
    if not species_cols:
        raise ValueError("HOG table has no assembly columns: " + p)
    for r in df.to_dict("records"):
        hog = r["HOG"]
        for col in species_cols:
            genes = r[col]
            if not isinstance(genes, str) or not genes.strip():
                continue
            assembly = col
            for suf in _FASTA_SUFFIXES:
                if assembly.endswith(suf):
                    assembly = assembly[: -len(suf)]
                    break
            for g in genes.split(","):
                g = g.strip()
                if g:
                    rows.append((g, hog, assembly, r.get("OG", r.get("Orthogroup", "")),
                                 r.get("Gene Tree Parent Clade", ""), level))
    long = pd.DataFrame(rows, columns=["gene_ID", "ogg_cluster", "assembly_ID",
                                       "Orthogroup", "Gene Tree Parent Clade", "HOG_level"])
    if long.duplicated(["assembly_ID", "gene_ID"]).any():
        raise ValueError("a gene occurs more than once within the same assembly/HOG level: " + p)
    long = long.sort_values(["ogg_cluster", "gene_ID"]).reset_index(drop=True)
    result = long if detailed else long[["gene_ID", "ogg_cluster", "assembly_ID"]]
    # Preserve empty columns too: an outgroup column may be empty below N0.
    result.attrs['assembly_columns'] = assemblies
    return result


def parse_orthogroups(results_dir):
    p = os.path.join(results_dir, "Orthogroups", "Orthogroups.tsv")
    if not os.path.isfile(p):
        raise FileNotFoundError("Orthogroups.tsv not found under %s" % results_dir)
    df = pd.read_csv(p, sep="\t", dtype=str, keep_default_na=False)
    og_col = df.columns[0]
    rows = []
    for _, r in df.iterrows():
        og = str(r[og_col])
        for col in df.columns[1:]:
            genes = r[col]
            if not isinstance(genes, str) or not genes.strip():
                continue
            assembly = col
            for suf in _FASTA_SUFFIXES:
                if assembly.endswith(suf):
                    assembly = assembly[: -len(suf)]
                    break
            for g in genes.split(","):
                g = g.strip()
                if g:
                    rows.append((g, og, assembly))
    long = pd.DataFrame(rows, columns=["gene_ID", "ogg_cluster", "assembly_ID"])
    long = long.sort_values(["ogg_cluster", "gene_ID"]).reset_index(drop=True)
    return long


def parse_families(results_dir, level="N0", parsed_output=None):
    _validate_level(level)
    if level != "OG":
        detail = parse_hogs(results_dir, level, detailed=True)
        long = detail[["gene_ID", "ogg_cluster", "assembly_ID"]]
    elif level == "OG":
        long = parse_orthogroups(results_dir)
    out_dir = ("Phylogenetic_Hierarchical_Orthogroups" if level != "OG"
               else "Orthogroups")
    destination = parsed_output or os.path.join(results_dir, out_dir)
    os.makedirs(destination, exist_ok=True)
    out = os.path.join(destination, level + ".long.tsv")
    long.to_csv(out, sep="\t", index=False)
    if level != "OG":
        detail.to_csv(os.path.join(destination, level + ".metadata.long.tsv"), sep="\t", index=False)
    return long

def build_parser():
    p = argparse.ArgumentParser(
        prog="orthofinder_process",
        description="Run OrthoFinder and parse families (N0 HOG by default)",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    source = p.add_mutually_exclusive_group(required=True)
    source.add_argument("-i", "--input",
                   help="directory of assembly protein fastas")
    source.add_argument("--results-dir", help="parse an existing run without rerunning OrthoFinder")
    p.add_argument("-o", "--output-dir", default=None,
                   help="OrthoFinder -o results directory (or auto-discover)")
    p.add_argument("-n", "--name", default=None,
                   help="OrthoFinder -n results name suffix")
    p.add_argument("-t", "--threads-blast", type=int, default=16)
    p.add_argument("-a", "--threads-analysis", type=int, default=16)
    p.add_argument("-I", "--inflation", type=float, default=1.2)
    p.add_argument("--step", choices=["all"], default="all")
    p.add_argument("-M", "--method", choices=["msa", "dendroblast"], default="msa")
    p.add_argument("-S", "--search", default="diamond")
    p.add_argument("-A", "--msa", default="famsa")
    p.add_argument("-T", "--tree-method", default="fasttree")
    p.add_argument("--fasttree", help="fasttree_gpu executable path/name when -T fasttree_gpu")
    p.add_argument("--fasttree-backend", choices=("auto", "cpu", "cuda"), default="auto")
    p.add_argument("--gpu-device", type=int, default=0)
    p.add_argument("-s", "--species-tree", default=None, help="rooted species tree (optional)")
    p.add_argument("-y", "--split-hogs", action="store_true")
    p.add_argument("--level", default=None,
                   help="HOG node (N0, N1, ...), all for separate available HOG tables, or OG (default N0 for OrthoFinder, OG for Windows RBH)")
    p.add_argument("--list-levels", action="store_true", help="list available HOG files without parsing")
    p.add_argument("--parsed-output", help="directory for converted tables (separate from inference -o)")
    return p


def run_orthofinder_cli():
    p = build_parser()
    args = p.parse_args()
    if args.input and _windows_fallback() and args.level not in (None, "OG"):
        p.error("Windows RBH produces OG-level groups. Use --results-dir with completed OrthoFinder results for HOGs.")
    if args.level and args.level != "all":
        _validate_level(args.level)
    if args.list_levels and not args.results_dir:
        p.error("--list-levels requires --results-dir")

    if args.results_dir:
        results = find_results_dir(args.results_dir)
    else:
        results = run_orthofinder(args.input, threads_blast=args.threads_blast,
                              threads_analysis=args.threads_analysis,
                              inflation=args.inflation,
                              output_dir=args.output_dir,
                              results_name=args.name, step=args.step,
                              method=args.method, search_program=args.search,
                              msa_program=args.msa, tree_program=args.tree_method,
                              species_tree=args.species_tree, split_hogs=args.split_hogs,
                              fasttree=args.fasttree, fasttree_backend=args.fasttree_backend, gpu_device=args.gpu_device)
    print("results dir : %s" % results)
    rbh = (Path(results) / "windows_rbh.json").is_file()
    args.level = args.level or ("OG" if rbh else "N0")
    if rbh and args.level != "OG":
        p.error("Windows RBH results contain OG-level candidate groups only.")
    levels = available_hog_levels(results)
    print("available HOG levels: " + (", ".join(levels) or "none"))
    if not rbh and "N0" not in levels:
        print("WARNING: N0.tsv is absent; other nodes do not replace the root HOGs.")
    if args.list_levels:
        return
    selected = levels if args.level == "all" else [args.level]
    if not selected:
        p.error("no HOG node files found")
    for level in selected:
        long = parse_families(results, level=level, parsed_output=args.parsed_output)
        print("%s: %d genes, %d groups, %d represented assemblies"
              % (level, len(long), long["ogg_cluster"].nunique(), long["assembly_ID"].nunique()))


if __name__ == "__main__":
    run_orthofinder_cli()
