"""Prepare Ensembl Plants proteins, a Pfam HMM and a reviewed UniProt reference."""
import gzip
import json
from pathlib import Path
import re
import shutil
import tempfile
from urllib.parse import urlencode, unquote
from urllib.request import Request, urlopen

from Bio import SeqIO

COMMAND = "fetch-plant"
OUTPUTS = ("assembly_manifest.tsv", "family.hmm", "reference.faa", "sources.json")
UNIPROT = "https://rest.uniprot.org/uniprotkb"


def add_parser(subparsers):
    parser = subparsers.add_parser(COMMAND, help="download public plant family identification inputs",
        description="Download Ensembl Plants proteins and matching GFF3, a Pfam HMM and a reviewed "
        "UniProt reference. Produces assembly_manifest.tsv, family.hmm and reference.faa for oggi identify.")
    parser.add_argument("--species", required=True, help="Ensembl Plants species, e.g. arabidopsis_thaliana")
    parser.add_argument("--pfam", required=True, help="Pfam accession for the target family, e.g. PF00101 for RBCS")
    parser.add_argument("--reference", help="optional reviewed UniProt accession in this species with this Pfam")
    parser.add_argument("--release", type=int, default=62, help="numbered Ensembl Plants release (default 62)")
    parser.add_argument("-o", "--output", required=True, help="new directory for downloaded inputs")
    parser.set_defaults(func=fetch)
    return parser


def response(url):
    return urlopen(Request(url, headers={"User-Agent": "oggi plant reference downloader"}), timeout=90)


def download(url, path):
    with response(url) as src, path.open("wb") as dst:
        shutil.copyfileobj(src, dst)
        length = src.headers.get("Content-Length")
        if length and dst.tell() != int(length):
            raise ValueError(f"Incomplete download from {url}")


def proteome_url(base, species):
    directory = f"{base}/fasta/{species}/pep/"
    with response(directory) as src:
        names = re.findall(r'href="([\w.-]+\.pep\.all\.fa\.gz)"', src.read().decode())
    if len(names) != 1:
        raise ValueError(f"Expected one annotated proteome at {directory}, found {len(names)}.")
    return directory + names[0], names[0].removesuffix(".pep.all.fa.gz")


def reference_urls(species, pfam, accession):
    organism = species.replace("_", " ")
    query = f'(reviewed:true) AND (organism_name:"{organism}") AND (xref:pfam-{pfam})'
    if accession:
        query += f" AND (accession:{accession})"
    url = UNIPROT + "/search?" + urlencode(dict(query=query, size=1, format="json",
                                                  fields="accession,organism_name,xref_pfam"))
    with response(url) as src:
        records = json.load(src)["results"]
    if not records:
        raise ValueError(f"No reviewed UniProt reference matches {organism}, {pfam} and the requested accession.")
    entry = records[0]
    if not any(x["database"] == "Pfam" and x["id"] == pfam for x in entry["uniProtKBCrossReferences"]):
        raise ValueError("The returned reference lacks the requested Pfam annotation.")
    return url, UNIPROT + "/" + entry["primaryAccession"] + ".fasta", entry


def prepare_loci(folder):
    chosen = {}
    translations = 0
    with gzip.open(folder / "proteome.fa.gz", "rt", encoding="utf-8") as src:
        for record in SeqIO.parse(src, "fasta"):
            match = re.search(r"(?:^|\s)gene:(\S+)", record.description)
            if not match:
                raise ValueError(f"Protein {record.id} has no Ensembl gene ID.")
            gene = match[1]
            translations += 1
            previous = chosen.get(gene)
            if previous is None or len(record) > len(previous) or (len(record) == len(previous) and record.id < previous.id):
                chosen[gene] = record
    if not chosen:
        raise ValueError("Empty protein FASTA.")
    located = set()
    with gzip.open(folder / "annotation.gff3.gz", "rt", encoding="utf-8") as src, (folder / "genes.bed").open("w", encoding="utf-8") as bed:
        for line in src:
            if line.startswith("#"):
                continue
            fields = line.rstrip("\r\n").split("\t")
            if len(fields) != 9:
                continue
            match = re.search(r"(?:^|;)ID=gene:([^;]+)", fields[8])
            if match and (gene := unquote(match[1])) in chosen:
                if gene in located:
                    raise ValueError(f"Multiple gene coordinates for {gene}.")
                bed.write(f"{fields[0]}\t{int(fields[3])-1}\t{fields[4]}\t{gene}\t0\t{fields[6]}\n")
                located.add(gene)
    if len(located) != len(chosen):
        raise ValueError(f"Missing gene coordinates for {len(chosen)-len(located)} translated loci.")
    with (folder / "genes.faa").open("w", encoding="utf-8") as out:
        for gene, protein in chosen.items():
            out.write(f">{gene} protein:{protein.id}\n{protein.seq}\n")
    return translations, len(chosen)


def fetch(args):
    species = args.species.strip().lower().replace(" ", "_")
    pfam = args.pfam.upper()
    if not re.fullmatch(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)+", species) or args.release < 1:
        raise ValueError("Enter an Ensembl Plants species name and a positive release number.")
    if not re.fullmatch(r"PF\d{5}", pfam) or (args.reference and not re.fullmatch(r"[A-Z0-9]{6,10}", args.reference)):
        raise ValueError("Invalid Pfam or UniProt accession.")
    dest = Path(args.output).resolve()
    if dest.exists():
        raise ValueError(f"Output already exists: {dest}. Reuse its inputs or select a new directory.")
    dest.parent.mkdir(parents=True, exist_ok=True)
    base = f"https://ftp.ensemblgenomes.ebi.ac.uk/pub/plants/release-{args.release}"
    pep_url, assembly = proteome_url(base, species)
    search, ref_url, entry = reference_urls(species, pfam, args.reference)
    urls = {"proteome.fa.gz": pep_url,
            "annotation.gff3.gz": f"{base}/gff3/{species}/{assembly}.{args.release}.gff3.gz",
            "family.hmm.gz": f"https://www.ebi.ac.uk/interpro/api/entry/pfam/{pfam}/?annotation=hmm",
            "reference.faa": ref_url}
    with tempfile.TemporaryDirectory(dir=dest.parent, prefix=".oggi-fetch-") as temp:
        stage = Path(temp) / "inputs"
        stage.mkdir()
        for name, url in urls.items():
            print(f"Downloading {name} from {url}", flush=True)
            download(url, stage / name)
        with gzip.open(stage / "family.hmm.gz", "rb") as src:
            hmm = src.read()
        if not re.search(rb"^ACC\s+" + pfam.encode() + rb"(?:\.\d+)?\s*$", hmm, re.M) or not hmm.rstrip().endswith(b"//"):
            raise ValueError("Downloaded HMM does not match the requested Pfam accession.")
        (stage / "family.hmm").write_bytes(hmm)
        ref = SeqIO.read(stage / "reference.faa", "fasta")
        if entry["primaryAccession"] not in ref.id.split("|") or not len(ref):
            raise ValueError("Downloaded reference FASTA does not match the UniProt record.")
        translations, genes = prepare_loci(stage)
        (stage / "assembly_manifest.tsv").write_text(
            f"assembly\tpep\tbed\n{assembly}\t{dest/'genes.faa'}\t{dest/'genes.bed'}\n", encoding="utf-8")
        provenance = dict(species=species, assembly=assembly, release=args.release, pfam=pfam,
                          uniprot=entry["primaryAccession"], uniprot_query=search, sources=urls,
                          translations=translations, protein_coding_loci=genes,
                          selection="Longest protein per Ensembl gene, breaking ties by protein ID.")
        (stage / "sources.json").write_text(json.dumps(provenance, indent=2)+"\n", encoding="utf-8")
        stage.rename(dest)
    print(f"Prepared {genes} protein-coding loci from {translations} annotated proteins in {dest}.")
