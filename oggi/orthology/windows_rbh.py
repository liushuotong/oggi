"""Cross-proteome candidate groups for native Windows using bundled DIAMOND."""
import csv
import json
from itertools import combinations
from pathlib import Path
import subprocess
import tempfile

from networkx.utils import UnionFind

from oggi.clustering.data import fasta


def _best_hits(query, database, work, threads):
    hits = work / "hits.tsv"
    subprocess.run(["diamond", "blastp", "-q", str(query), "-d", str(database), "-o", str(hits),
                    "--outfmt", "6", "qseqid", "sseqid", "bitscore", "--top", "0",
                    "--sensitive", "--evalue", "1e-5", "--query-cover", "50", "--subject-cover", "50",
                    "--threads", str(threads)], check=True)
    best = {}
    with hits.open(encoding="ascii", newline="") as source:
        for row in csv.reader(source, delimiter="\t"):
            q, target, score = int(row[0]), int(row[1]), float(row[2])
            if q not in best or score > best[q][0]:
                best[q] = (score, {target})
            elif score == best[q][0]:
                best[q][1].add(target)
    return best


def run(proteomes, output, threads):
    """Connect tied reciprocal best hits per species pair. Keep unlinked proteins."""
    paths = sorted(map(Path, proteomes))
    species = [p.stem for p in paths]
    if len(set(species)) != len(paths) or "Orthogroup" in species:
        raise ValueError("Proteome filenames must give distinct assembly names other than Orthogroup.")
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as temp:
        work = Path(temp)
        pairs = 0
        labels = []
        databases = []
        for i, path in enumerate(paths):
            source = work / f"species{i}.faa"
            with source.open("w", encoding="ascii") as f:
                for gene, sequence in fasta(path).items():
                    if "," in gene:
                        raise ValueError(f"Protein ID contains the group-table separator: {gene}")
                    n = len(labels)
                    labels.append((i, gene))
                    f.write(f">{n}\n{sequence}\n")
            db = work / f"species{i}.dmnd"
            subprocess.run(["diamond", "makedb", "--in", str(source), "-d", str(db),
                            "--threads", str(threads)], check=True)
            databases.append((source, db))
        groups = UnionFind(range(len(labels)))
        for a, b in combinations(databases, 2):
            forward = _best_hits(a[0], b[1], work, threads)
            reverse = _best_hits(b[0], a[1], work, threads)
            for q, (_, hits) in forward.items():
                for target in hits:
                    if target in reverse and q in reverse[target][1]:
                        groups.union(q, target)
                        pairs += 1
        result = work / "result"
        tables = result / "Orthogroups"
        tables.mkdir(parents=True)
        components = sorted(groups.to_sets(), key=min)
        with (tables / "Orthogroups.tsv").open("w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f, delimiter="\t", lineterminator="\n")
            writer.writerow(["Orthogroup", *species])
            for i, members in enumerate(components, 1):
                cells = [[] for _ in species]
                for n in sorted(members):
                    assembly, gene = labels[n]
                    cells[assembly].append(gene)
                writer.writerow([f"RBH{i:07d}", *(", ".join(x) for x in cells)])
        summary = {"method": "diamond-reciprocal-best-hits", "level": "OG", "species": species,
                   "evalue": 1e-5, "minimum_query_and_subject_coverage_percent": 50,
                   "proteins": len(labels), "reciprocal_pairs": pairs,
                   "groups": len(components), "singletons": sum(len(c) == 1 for c in components)}
        (result / "windows_rbh.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        if output.exists():
            raise FileExistsError(f"Output already exists: {output}")
        result.rename(output)
    return str(output)
