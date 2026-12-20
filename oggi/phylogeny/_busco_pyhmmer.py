"""Isolated BUSCO 6.1.0 protein search adapter. Run with python -P to avoid busco.py."""
from pathlib import Path


def search(runner):
    import pyhmmer

    jobs = list(runner.generate_job_args())
    if runner.mode != "proteins" or len({seq for _, seq, _ in jobs}) != 1:
        raise RuntimeError("PyHMMER requires one protein FASTA and a nonempty marker set")
    with pyhmmer.easel.SequenceFile(
        jobs[0][1], digital=True, alphabet=pyhmmer.easel.Alphabet.amino()
    ) as fasta:
        targets = fasta.read_block()

    def models():
        # Use BUSCO's filenames, as odb12 model names may omit the taxon.
        for marker, _, _ in jobs:
            path = Path(runner.lineage_dataset) / "hmms" / (marker + ".hmm")
            with pyhmmer.plan7.HMMFile(str(path)) as source:
                yield source.read()

    # PyHMMER yields results in query order. Keep BUSCO's domain table parser,
    # score and length thresholds, duplicate handling and sequence export.
    results = pyhmmer.hmmsearch(models(), targets, cpus=runner.cpus, parallel="queries")
    for hits, (_, _, filename) in zip(results, jobs, strict=True):
        with (Path(runner.results_dir) / filename).open("wb") as output:
            hits.write(output, format="domains")
    runner.write_checkpoint_file()


if __name__ == "__main__":
    from busco import run_BUSCO
    from busco.busco_tools.hmmer import HMMERRunner

    HMMERRunner.run_jobs = search
    run_BUSCO.main()
