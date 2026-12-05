"""AGAT annotation processing, translation and BED extraction."""
import glob
import os
import shutil
import subprocess

FASTA_LINE_LIMIT = 60000      # Bio::DB::Fasta cannot index lines >= 65536


def wrap_fasta_for_agat(src, dst, width=60):
    """If any sequence line exceeds FASTA_LINE_LIMIT chars, write a wrapped
    copy of the fasta (Bio::DB::Fasta used by AGAT cannot index very long
    lines) and return dst; otherwise return src unchanged."""
    long = False
    with open(src) as fh:
        for line in fh:
            if not line.startswith(">"):
                if len(line.rstrip("\n")) > FASTA_LINE_LIMIT:
                    long = True
                    break
    if not long:
        return src
    with open(src) as fin, open(dst, "w") as fout:
        for line in fin:
            if line.startswith(">"):
                fout.write(line)
            else:
                seq = line.strip()
                for i in range(0, len(seq), width):
                    fout.write(seq[i:i + width] + "\n")
    return dst


def _cleanup_agat_logs():
    """Remove AGAT log/tmp directories from the current working directory.
    AGAT creates them next to wherever the pipeline is run."""
    for pat in ("agat_log_*", "agat_tmp_*"):
        for d in glob.glob(os.path.join(os.getcwd(), pat)):
            if os.path.isdir(d):
                shutil.rmtree(d, ignore_errors=True)


def run_agat(cmd, shell=False, quiet=False):
    """Run an AGAT command; on success clean up its log/tmp directories.
    On failure the directories are kept for debugging and the error is
    re-raised. quiet=True captures the command's stdout/stderr and only
    replays it when the command fails."""
    if os.name == 'nt' and not shell and isinstance(cmd, (list, tuple)) and cmd[0].endswith('.pl'):
        perl = shutil.which('perl')
        script = shutil.which(cmd[0])
        if script is None:
            # .pl is not necessarily registered in Windows PATHEXT.
            script = next((os.path.join(d, cmd[0]) for d in os.get_exec_path()
                           if os.path.isfile(os.path.join(d, cmd[0]))), None)
        if not perl or not script:
            raise FileNotFoundError('AGAT requires perl and %s on PATH' % cmd[0])
        cmd = [perl, script] + list(cmd[1:])
    try:
        if quiet:
            subprocess.run(cmd, shell=shell, check=True,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, errors="replace")
        else:
            subprocess.run(cmd, shell=shell, check=True)
    except subprocess.CalledProcessError as exc:
        print("AGAT step failed - agat_log_*/agat_tmp_* kept for debugging")
        if quiet and exc.stdout:
            print(exc.stdout)
        raise
    _cleanup_agat_logs()


def sub_collinearity_gff_process(gff_file, seq_file):
    # use AGAT to process gff file and extract gene sequences
    seq_base_name = os.path.splitext(os.path.basename(seq_file))[0]
    gff_base_name = os.path.splitext(os.path.basename(gff_file))[0]

    # step 1: get longest transcript for each gene
    cmd_keep_longest = f"agat_sp_keep_longest_isoform.pl --gff {gff_file} \
        -o {gff_base_name}.gff"

    # step 2: extract cds (cDNA) from gff (wrap the genome fasta first:
    # AGAT's Bio::DB::Fasta cannot index unwrapped lines >= 65536 chars)
    fasta_in = wrap_fasta_for_agat(seq_file, f"{seq_base_name}.wrapped.fa")
    cmd_ex_cds = f"agat_sp_extract_sequences.pl --gff {gff_base_name}.gff \
        --fasta {fasta_in} -o {seq_base_name}.cds --cdna"

    # step 3: protein directly with -p (AGAT v1.7 dropped the separate
    # agat_sp_translate_sequences.pl script)
    cmd_cds2pep = f"agat_sp_extract_sequences.pl --gff {gff_base_name}.gff \
        --fasta {fasta_in} -o {seq_base_name}.pep -p"

    # step 4: gff to bed
    cmd_gff2bed = f"agat_convert_sp_gff2bed.pl --gff {gff_base_name}.gff \
        -o {gff_base_name}.bed"

    run_agat(cmd_keep_longest, shell=True)
    run_agat(cmd_ex_cds, shell=True)
    run_agat(cmd_cds2pep, shell=True)
    if fasta_in != seq_file and os.path.exists(fasta_in):
        os.remove(fasta_in)
    run_agat(cmd_gff2bed, shell=True)

    return f"{gff_base_name}.gff", f"{seq_base_name}.cds", f"{seq_base_name}.pep", f"{gff_base_name}.bed"

def run_sub_collinearity_pre_process(gff_file_path, seq_file_path):
    for gff in gff_file_path:
        for seq in seq_file_path:
            if os.path.splitext(os.path.basename(gff))[0] == os.path.splitext(os.path.basename(seq))[0]:
                gff_path, seq_path, pep_path, bed_path = sub_collinearity_gff_process(gff, seq)
