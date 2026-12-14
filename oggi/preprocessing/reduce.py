"""Prepare representative isoforms, proteins and genomic coordinates."""
import glob
import hashlib
import os
import platform
import shutil
import subprocess
import sys
from importlib.resources import files
from tempfile import NamedTemporaryFile

from ..inputs import _stem

PROTEIN_EXTS = (".pep", ".fa", ".fasta", ".faa")
GFF_EXTS = (".gff", ".gff3")


def _looks_like_fasta(path):
    """Return True when the first non-empty line of the file starts with '>'."""
    try:
        with open(path) as fh:
            for line in fh:
                if line.strip():
                    return line.lstrip().startswith(">")
    except OSError:
        return False
    return False


class _ProgressBar:
    """Minimal stdout progress bar (stdlib only). Redraws a single line on
    a terminal; prints one line per step when output is redirected."""

    def __init__(self, total, label="reduce", width=28):
        self.total = total
        self.label = label
        self.width = width
        self.done = 0
        self._line_len = 0
        self._tty = sys.stdout.isatty()
        if self._tty and self.total > 0:
            self._draw("")

    def status(self, text):
        if self._tty:
            self._draw(text)

    def advance(self, text=""):
        self.done += 1
        if self._tty:
            self._draw(text)
        else:
            print("%s %d/%d %s" % (self.label, self.done, self.total, text))

    def close(self):
        if self._tty and self.total > 0:
            sys.stdout.write("\n")
            sys.stdout.flush()

    def _draw(self, text):
        frac = min(self.done / max(self.total, 1), 1.0)
        filled = int(round(self.width * frac))
        line = "%s [%s%s] %d/%d %3d%% %s" % (
            self.label, "#" * filled, "-" * (self.width - filled),
            self.done, self.total, int(frac * 100), text)
        sys.stdout.write("\r" + line + " " * max(self._line_len - len(line), 0))
        sys.stdout.flush()
        self._line_len = len(line)


# --- reduce --fast: Rust engine (oggi/reduce_rs) ---------------------------
# Semantic equivalents of the three AGAT scripts used by `oggi reduce`. Built
# with `cargo build --release`; on real data the outputs are byte-identical to
# AGAT --cpu 0 except for the documented deviations in reduce_rs/README.md.

REDUCE_RS_BINARIES = (
    "agat_sp_keep_longest_isoform",
    "agat_sp_extract_sequences",
    "agat_convert_sp_gff2bed",
)
REDUCE_RS_ENV = "OGGI_REDUCE_RS"


def prefer_native_preprocessing():
    """Use the installed backend or build bundled sources on Apple Silicon."""
    if sys.platform != "darwin" or platform.machine() != "arm64":
        return False
    if os.environ.get(REDUCE_RS_ENV):
        return True  # validate the override in the CLI subprocess, never exit the TUI
    return find_reduce_rs_engine(build=False) is not None or bool(_find_cargo())


def _exe(name):
    """Platform executable name for a reduce_rs binary."""
    return name + (".exe" if os.name == "nt" else "")


def _workspace_reduce_rs_dir():
    """Locate the Rust workspace in a checkout or an installed distribution."""
    return str(files("reduce_rs"))


def _check_engine_dir(path):
    """Return the absolute engine directory when it holds all three binaries."""
    if not path:
        return None
    path = os.path.abspath(path)
    if all(os.path.isfile(os.path.join(path, _exe(n))) for n in REDUCE_RS_BINARIES):
        return path
    return None


def _find_cargo():
    """Locate cargo. rustup installs it in ~/.cargo/bin, which is often missing
    from PATH in non-login shells, so that directory is probed explicitly."""
    found = shutil.which("cargo")
    if found:
        return found
    for base in (os.environ.get("CARGO_HOME"),
                 os.path.join(os.path.expanduser("~"), ".cargo")):
        if not base:
            continue
        for name in ("cargo", "cargo.exe"):
            cand = os.path.join(base, "bin", name)
            if os.path.isfile(cand):
                return cand
    return None


def _reduce_rs_cache(workspace):
    """Writable, source-versioned build cache, including for installed wheels."""
    digest = hashlib.sha256()
    for pattern in ("Cargo.toml", "Cargo.lock", "*/Cargo.toml", "*/src/*.rs"):
        for path in sorted(glob.glob(os.path.join(workspace, pattern))):
            with open(path, "rb") as source:
                digest.update(source.read())
    base = os.environ.get("OGGI_REDUCE_CACHE")
    if not base:
        base = os.path.join(os.environ.get("LOCALAPPDATA") or
                            os.environ.get("XDG_CACHE_HOME") or
                            os.path.join(os.path.expanduser("~"), ".cache"), "oggi", "reduce_rs")
    return os.path.abspath(os.path.join(base, sys.platform + "-" + digest.hexdigest()[:16]))


def _build_reduce_rs(workspace):
    """One-off `cargo build --release`; returns the binary dir or None."""
    crate = os.path.join(workspace, "Cargo.toml")
    cargo = _find_cargo()
    if not (cargo and os.path.isfile(crate)):
        return None
    print("reduce --fast: building reduce_rs once (cargo build --release)")
    env = dict(os.environ)
    env["PATH"] = os.path.dirname(cargo) + os.pathsep + env.get("PATH", "")
    target = _reduce_rs_cache(workspace)
    proc = subprocess.run([cargo, "build", "--release", "--offline", "--locked",
                           "--manifest-path", crate, "--target-dir", target],
                          cwd=workspace, env=env, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True, errors="replace")
    if proc.returncode != 0:
        print(proc.stdout)
        return None
    return _check_engine_dir(os.path.join(target, "release"))


def _build_instructions(detail=None):
    """Build/point-at-the-engine hint shared by the --fast error paths."""
    return (
        "%s"
        "  build it with:  cargo build --release --manifest-path %s\n"
        "  then either pass --reduce-rs <dir> or set %s=<dir> to a directory\n"
        "  containing: %s\n"
        "  or drop --fast to run the AGAT (perl) engine."
        % (detail or "",
           os.path.join(_workspace_reduce_rs_dir(), "Cargo.toml"), REDUCE_RS_ENV,
           ", ".join(_exe(n) for n in REDUCE_RS_BINARIES)))


def find_reduce_rs_engine(explicit=None, build=True):
    """Locate the directory holding the three reduce_rs binaries.

    An explicitly requested location (--reduce-rs or $OGGI_REDUCE_RS) is
    authoritative: when it is given but does not hold all three binaries this
    exits instead of quietly using a different engine. Otherwise the search is
    <repo>/oggi/reduce_rs/target/release, PATH, then a one-off cargo build.
    Returns None when no engine is available.
    """
    requested = explicit or os.environ.get(REDUCE_RS_ENV)
    if requested:
        found = _check_engine_dir(requested)
        if found:
            return found
        sys.exit("error: %s does not hold the reduce_rs binaries: %s\n%s"
                 % ("--reduce-rs" if explicit else "$" + REDUCE_RS_ENV,
                    requested,
                    _build_instructions("  each of these must exist there: %s\n"
                                        % ", ".join(_exe(n) for n in REDUCE_RS_BINARIES))))
    workspace = _workspace_reduce_rs_dir()
    found = _check_engine_dir(os.path.join(workspace, "target", "release"))
    if found:
        return found
    if all(shutil.which(n) for n in REDUCE_RS_BINARIES):
        return ""                       # binaries are on PATH
    found = _check_engine_dir(os.path.join(_reduce_rs_cache(workspace), "release"))
    if found:
        return found
    if build:
        return _build_reduce_rs(workspace)
    return None


def require_reduce_rs_engine(explicit=None):
    """Return the engine directory for --fast, or exit with build instructions."""
    engine = find_reduce_rs_engine(explicit)
    if engine is not None:
        return engine
    sys.exit("error: --fast needs the Rust engine (oggi/reduce_rs), which was not found.\n"
             + _build_instructions())


def _run_reduce_fast(engine, keep_longest, extract, gff2bed, progress=None):
    """Run one assembly through the Rust engine: (<asm>.gff, <asm>.pep, <asm>.bed).

    The Rust binaries take the same arguments as the AGAT scripts; `--force` is
    required for keep_longest because it refuses to overwrite by default (same
    as AGAT). The genome is read directly: the wrap_fasta_for_agat workaround
    exists only for Bio::DB::Fasta's line-length limit and is not needed here.
    """
    def run(argv, label):
        if progress is not None:
            progress.status(label)
        exe = os.path.join(engine, _exe(argv[0])) if engine else argv[0]
        subprocess.run([exe] + argv[1:], check=True)

    run(["agat_sp_keep_longest_isoform", "--gff", extract[0], "-o", keep_longest,
         "--force"], "keep longest isoform")
    run(["agat_sp_extract_sequences", "--gff", keep_longest, "--fasta", extract[1],
         "-o", extract[2], "-p"], "extract pep")
    run(["agat_convert_sp_gff2bed", "--gff", keep_longest, "-o", gff2bed], "gff2bed")


def add_reduce_parser(sp):
    p = sp.add_parser(
        "reduce",
        help="per-assembly preprocessing: longest isoform -> CDS -> pep + bed (AGAT)")
    p.add_argument("--gff-dir", required=True,
                   help="directory of per-assembly .gff/.gff3 files")
    p.add_argument("--genome-dir", required=True,
                   help="directory of matching genome fasta files")
    p.add_argument("-o", "--output", required=True,
                   help="output directory for <assembly>.gff/.pep/.bed and manifest")
    p.add_argument("--skip-existing", action="store_true")
    p.add_argument("--fast", dest="fast_mode", action="store_true",
                   help="use the optional Rust engine instead of the default AGAT (Perl); "
                        "see reduce_rs/README.md for compatibility notes")
    p.add_argument("--reduce-rs", dest="reduce_rs", default=None, metavar="DIR",
                   help="directory holding the reduce_rs binaries (default: "
                        "$%s, then oggi/reduce_rs/target/release; only used with --fast)" % REDUCE_RS_ENV)
    p.set_defaults(func=run_reduce, fast_mode=False)
    return p


def _run_reduce_agat(scp, gff, genome, prefix, progress=None):
    """AGAT (perl) engine: (<asm>.gff, <asm>.pep, <asm>.bed). Original path."""
    def status(text):
        if progress is not None:
            progress.status(text)
    # AGAT's Bio::DB::Fasta cannot index unwrapped fasta lines (>= 65536 chars);
    # wrap a copy when needed
    status("wrap fasta")
    genome_for_agat = scp.wrap_fasta_for_agat(genome, prefix + ".genome.fa")
    try:
        status("longest isoform")
        scp.run_agat(["agat_sp_keep_longest_isoform.pl", "--gff", gff,
                      "-o", prefix + ".gff"], quiet=True)
        # extract proteins directly with -p
        status("extract pep")
        scp.run_agat(["agat_sp_extract_sequences.pl",
                      "--gff", prefix + ".gff",
                      "--fasta", genome_for_agat,
                      "-o", prefix + ".pep", "-p"], quiet=True)
    finally:
        if genome_for_agat != genome and os.path.exists(genome_for_agat):
            os.remove(genome_for_agat)
    status("gff2bed")
    scp.run_agat(["agat_convert_sp_gff2bed.pl", "--gff", prefix + ".gff",
                  "-o", prefix + ".bed"], quiet=True)


def run_reduce(args):
    os.makedirs(args.output, exist_ok=True)
    gffs = sorted(f for f in glob.glob(os.path.join(args.gff_dir, "*"))
                  if f.lower().endswith(GFF_EXTS))
    genomes = sorted(f for f in glob.glob(os.path.join(args.genome_dir, "*"))
                     if f.lower().endswith(PROTEIN_EXTS + (".fna", ".fasta")))
    by_stem = {_stem(g): g for g in genomes}
    if len(by_stem) != len(genomes) or len({_stem(g) for g in gffs}) != len(gffs):
        raise ValueError("Duplicate assembly names. Supply one GFF and one genome FASTA per assembly.")
    if any(os.path.samefile(args.output, folder) for folder in (args.gff_dir, args.genome_dir)):
        raise ValueError("Use a separate reduce output directory to protect the input files.")
    manifest = os.path.join(args.output, "assembly_manifest.tsv")
    fast = getattr(args, "fast_mode", False)

    # plan the work first so the total is known before anything runs
    plan = []
    for gff in gffs:
        asm = _stem(gff)
        genome = by_stem.get(asm)
        if genome is None:
            print("WARNING: no genome fasta matching %s" % gff)
            continue
        prefix = os.path.join(args.output, asm)
        complete = all(os.path.isfile(prefix + ext) and os.path.getsize(prefix + ext) > 0
                       for ext in ('.gff', '.pep', '.bed'))
        plan.append((asm, gff, genome, prefix, args.skip_existing and complete))

    if not plan:
        raise ValueError("No matching GFF and genome FASTA pairs. Check file extensions and assembly names.")
    todo = [item for item in plan if not item[4]]
    for asm, _, _, prefix, skipped in plan:
        if skipped:
            print("skip existing: %s" % (prefix + ".pep"))
    print("reduce: %d assemblies to process, %d skipped (already complete)"
          % (len(todo), len(plan) - len(todo)))

    # resolve the engine before touching any output, so a missing --fast
    # engine fails immediately instead of halfway through an assembly
    if fast:
        engine = require_reduce_rs_engine(getattr(args, "reduce_rs", None))
        print("reduce engine: reduce_rs (rust)%s"
              % (" at " + engine if engine else " from PATH"))
    else:
        engine = None
        print("reduce engine: AGAT (perl)")
    from . import agat as scp

    bar = _ProgressBar(len(todo))
    # A failed assembly must not publish a truncated sample list.
    out = NamedTemporaryFile("w", dir=args.output, delete=False, encoding="utf-8")
    try:
        with out:
            out.write("assembly\tpep\tbed\n")
            for asm, gff, genome, prefix, skipped in plan:
                if not skipped:
                    if fast:
                        _run_reduce_fast(engine, prefix + ".gff", (gff, genome, prefix + ".pep"),
                                         prefix + ".bed", progress=bar)
                    else:
                        _run_reduce_agat(scp, gff, genome, prefix, progress=bar)
                    bar.advance(asm)
                absolute = os.path.abspath(prefix)
                out.write(f"{asm}\t{absolute}.pep\t{absolute}.bed\n")
        os.replace(out.name, manifest)
    finally:
        if os.path.exists(out.name):
            os.unlink(out.name)
        bar.close()
    print("reduce done: %d assemblies -> %s" % (len(plan), manifest))
