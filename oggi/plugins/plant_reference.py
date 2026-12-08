"""Prepare Ensembl Plants proteins, a Pfam HMM and optional reviewed UniProt reference."""
import gzip
import json
from io import StringIO
from pathlib import Path
import re
import shutil
import tempfile
from urllib.parse import urlencode, unquote
from urllib.request import Request, urlopen

from Bio import SeqIO

COMMAND = "fetch-plant"
OUTPUTS = ("assembly_manifest.tsv", "family.hmm", "sources.json")
UNIPROT = "https://rest.uniprot.org/uniprotkb"


def add_parser(subparsers):
    parser = subparsers.add_parser(COMMAND, help="download public plant family identification inputs",
        description="Download Ensembl Plants proteins and matching GFF3, a Pfam HMM and optional reviewed "
        "UniProt reference. Produces assembly_manifest.tsv, family.hmm and sources.json. Explicit --reference selections also produce reference.faa.")
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--search", help="find papers and datasets by species and topic")
    selection.add_argument("--paper-doi", help="inspect publication data availability and linked datasets")
    selection.add_argument("--dataset-doi", help="list deposited files and download links for a dataset DOI")
    selection.add_argument("--species", help="Ensembl Plants species, e.g. arabidopsis_thaliana")
    parser.add_argument("--pfam", help="Pfam accession for the target family, e.g. PF00101 for RBCS")
    parser.add_argument("--reference", action="append", default=[], metavar="ACCESSION",
                        help="include this selected reviewed UniProt protein; repeat for a panel (default: profile only)")
    parser.add_argument("--reference-paper", action="append", default=[], metavar="ACCESSION=DOI",
                        help="record a source for a selected reference; repeat for additional papers")
    parser.add_argument("--release", type=int, default=62, help="numbered Ensembl Plants release (default 62)")
    parser.add_argument("-o", "--output", help="new directory for downloaded inputs")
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


def record_citations(item):
    citations = []
    for ref in item.get("references", []):
        cite = ref.get("citation", {})
        ids = {x["database"]: x["id"] for x in cite.get("citationCrossReferences", [])}
        if ids.get("DOI") or ids.get("PubMed"):
            citations.append(dict(title=cite.get("title"), doi=ids.get("DOI"), pmid=ids.get("PubMed"), scope=ref.get("referencePositions", [])))
    citations.sort(key=lambda r: not any("FUNCTION" in x for x in r["scope"]))
    return citations


def reference_candidates(query, focus=""):
    """Look up same-species reviewed proteins and their actual citation records."""
    words = query.strip().split()
    if len(words) < 2:
        raise ValueError("Supply a species name followed by one Pfam accession")
    species = " ".join(words[:-1]).replace("_", " ")
    pfam = words[-1].upper()
    if not re.fullmatch(r"[A-Za-z ]{3,100}", species) or not re.fullmatch(r"PF\d{5}", pfam):
        raise ValueError("Supply a species name followed by one Pfam accession")
    term = f'(reviewed:true) AND (organism_name:"{species}") AND (xref:pfam-{pfam})'
    if focus:
        if not re.fullmatch(r"[A-Za-z0-9_.;:-]{1,60}", focus):
            raise ValueError("Use one gene name or accession for the optional focus")
        clauses = [f'gene_exact:"{focus}"']
        if re.fullmatch(r"(?:[OPQ][0-9][A-Z0-9]{3}[0-9]|[A-NR-Z][0-9](?:[A-Z][A-Z0-9]{2}[0-9]){1,2})", focus):
            clauses.append(f'accession:{focus}')
        term += " AND (" + " OR ".join(clauses) + ")"
    url = UNIPROT + "/search?" + urlencode(dict(query=term, size=16, format="json"))
    with response(url) as src:
        data = json.load(src)
    candidates = []
    for item in data["results"]:
        if item.get("organism", {}).get("scientificName", "").casefold() != species.casefold():
            continue
        citations = record_citations(item)
        desc = item.get("proteinDescription", {}).get("recommendedName", {})
        candidates.append(dict(accession=item["primaryAccession"], protein=desc.get("fullName", {}).get("value"),
            species=item["organism"]["scientificName"],
            genes=[g["geneName"]["value"] for g in item.get("genes", []) if "geneName" in g], citations=citations[:3]))
    return {"query_url": url, "candidates": candidates, "page_size": 16,
            "citation_scope": "Citations are associated with a UniProt record. Check each article's experimental organism and protein before attributing an assay to this sequence."}

def reference_urls(species, pfam, accession):
    organism = species.replace("_", " ")
    query = f'(reviewed:true) AND (organism_name:"{organism}") AND (xref:pfam-{pfam})'
    if accession:
        query += f" AND (accession:{accession})"
    url = UNIPROT + "/search?" + urlencode(dict(query=query, size=1, format="json"))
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


def validate_options(args):
    if args.species and not (args.output and args.pfam):
        raise ValueError("--species requires --pfam and --output.")
    if not args.species and (args.output or args.pfam or args.reference or args.reference_paper):
        raise ValueError("Discovery modes print metadata. Use download options with --species.")


def fetch(args):
    validate_options(args)
    if not args.species:
        from .plant_sources import lookup
        for mode, value in (("search", args.search), ("paper", args.paper_doi), ("dataset", args.dataset_doi)):
            if value:
                print(json.dumps(lookup(mode, value), ensure_ascii=False, indent=2))
                return
    species = args.species.strip().lower().replace(" ", "_")
    pfam = args.pfam.upper()
    if not re.fullmatch(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)+", species) or args.release < 1:
        raise ValueError("Enter an Ensembl Plants species name and a positive release number.")
    accessions = list(dict.fromkeys(a.strip().upper() for item in args.reference for a in item.split(",")))
    if not re.fullmatch(r"PF\d{5}", pfam) or any(not re.fullmatch(r"[A-Z0-9]{6,10}", a) for a in accessions):
        raise ValueError("Invalid Pfam or UniProt accession.")
    from .plant_sources import doi_value
    papers = {accession: [] for accession in accessions}
    for source in args.reference_paper:
        accession, sep, doi = source.partition("=")
        accession = accession.upper()
        if not sep or accession not in papers:
            raise ValueError("--reference-paper must name a selected accession as ACCESSION=DOI")
        papers[accession].append(doi_value(doi))
    dest = Path(args.output).resolve()
    if dest.exists():
        raise ValueError(f"Output already exists: {dest}. Reuse its inputs or select a new directory.")
    dest.parent.mkdir(parents=True, exist_ok=True)
    base = f"https://ftp.ensemblgenomes.ebi.ac.uk/pub/plants/release-{args.release}"
    pep_url, assembly = proteome_url(base, species)
    panel = [reference_urls(species, pfam, accession) for accession in accessions]
    urls = {"proteome.fa.gz": pep_url,
            "annotation.gff3.gz": f"{base}/gff3/{species}/{assembly}.{args.release}.gff3.gz",
            "family.hmm.gz": f"https://www.ebi.ac.uk/interpro/api/entry/pfam/{pfam}/?annotation=hmm"}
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
        references = []
        if panel:
            with (stage / "reference.faa").open("w", encoding="utf-8") as out:
                for accession, (search, url, entry) in zip(accessions, panel):
                    with response(url) as src:
                        ref = SeqIO.read(StringIO(src.read().decode("utf-8")), "fasta")
                    if accession != entry["primaryAccession"] or accession not in ref.id.split("|") or not len(ref):
                        raise ValueError(f"Downloaded reference disagrees with requested accession {accession}")
                    SeqIO.write(ref, out, "fasta")
                    indexed = {(c["doi"] or "").casefold(): c for c in record_citations(entry)}
                    associations = []
                    for doi in dict.fromkeys(papers[accession]):
                        citation = indexed.get(doi.casefold())
                        associations.append({"doi": doi, "uniprot_citation": citation,
                                             "association": "cited by this UniProt record" if citation else "selected source; no matching DOI in this UniProt record"})
                    references.append(dict(accession=accession, description=ref.description, url=url,
                                           query=search, papers=associations))
        translations, genes = prepare_loci(stage)
        (stage / "assembly_manifest.tsv").write_text(
            f"assembly\tpep\tbed\n{assembly}\t{dest/'genes.faa'}\t{dest/'genes.bed'}\n", encoding="utf-8")
        provenance = dict(species=species, assembly=assembly, release=args.release, pfam=pfam,
                          references=references, sources=urls,
                          translations=translations, protein_coding_loci=genes,
                          selection="Longest protein per Ensembl gene, breaking ties by protein ID.")
        (stage / "sources.json").write_text(json.dumps(provenance, indent=2)+"\n", encoding="utf-8")
        stage.rename(dest)
    print(f"Prepared {genes} protein-coding loci from {translations} annotated proteins in {dest}.")
