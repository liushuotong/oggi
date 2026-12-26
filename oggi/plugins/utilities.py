"""Streaming FASTA and TSV utilities. Publish only complete new outputs."""
import csv
from contextlib import contextmanager
import gzip
import os
from pathlib import Path
from tempfile import NamedTemporaryFile


def _parser(sub, name, description):
    parser = sub.add_parser(name, help=description, description=description)
    parser.add_argument("--input", required=True, help="Input file (optionally .gz)")
    parser.add_argument("-o", "--output", required=True, help="New output file")
    parser.set_defaults(func=run, utility=name)
    return parser


def add_stats(sub):
    return _parser(sub, "fasta-stats", "Write ID and sequence length per FASTA record, counting gaps.")


def add_select(sub):
    parser = _parser(sub, "fasta-select", "Select exact first-token IDs in FASTA input order.")
    parser.add_argument("--ids", required=True, help="One unique ID per line. Missing IDs are errors.")
    return parser


def add_join(sub):
    parser = _parser(sub, "table-join", "Left join two headered TSVs. Unmatched rows receive empty fields.")
    from . import rust_tables
    parser.set_defaults(func=rust_tables.run)
    parser.add_argument("--backend", choices=("auto", "rust", "python"), default="auto",
                        help="Prefer Rust when available. Python fallback only if the binary is absent.")
    parser.add_argument("--right", required=True, help="Right table with unique keys")
    parser.add_argument("--key", required=True, help="Exact column name shared by both tables")
    return parser


def _read(name):
    path = Path(name)
    if not path.is_file():
        raise ValueError(f"Missing input file: {name}")
    opener = gzip.open if path.suffix.lower() == ".gz" else open
    return opener(path, "rt", encoding="utf-8-sig", newline="")


@contextmanager
def _output(path):
    path = Path(path)
    if os.path.lexists(path):
        raise FileExistsError(f"Output already exists: {path}")
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8", newline="")
    try:
        with temp:
            yield temp
        if os.name == "nt":
            os.rename(temp.name, path)
        else:
            os.link(temp.name, path)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def _records(name):
    from Bio.SeqIO.FastaIO import SimpleFastaParser
    with _read(name) as source:
        if source.read(1) != ">":
            raise ValueError("Expected a nonempty FASTA starting with >.")
        source.seek(0)
        seen = set()
        for title, seq in SimpleFastaParser(source):
            if not title.strip() or not seq or any(c.isspace() or c == ">" for c in seq):
                raise ValueError(f"Invalid or empty FASTA record {len(seen)+1}.")
            identifier = title.split()[0]
            if identifier in seen:
                raise ValueError(f"Duplicate FASTA ID: {identifier}")
            seen.add(identifier)
            yield identifier, title, seq


def _fasta(args, out):
    selected = args.utility == "fasta-select"
    wanted = set()
    if selected:
        with _read(args.ids) as ids:
            for n, line in enumerate(ids, 1):
                identifier = line.strip()
                if not identifier:
                    continue
                if len(identifier.split()) != 1 or identifier in wanted:
                    raise ValueError(f"Expected a single unique ID on line {n}.")
                wanted.add(identifier)
        if not wanted:
            raise ValueError("No FASTA IDs supplied.")
    else:
        writer = csv.writer(out, delimiter="\t", lineterminator="\n")
        writer.writerow(["id", "length"])
    for identifier, title, seq in _records(args.input):
        if not selected:
            writer.writerow([identifier, len(seq)])
        elif identifier in wanted:
            wanted.remove(identifier)
            out.write(f">{title}\n{seq}\n")
    if wanted:
        raise ValueError("Missing FASTA IDs: " + ", ".join(sorted(wanted)[:10]))


def _table(file, key):
    reader = csv.reader(file, delimiter="\t", strict=True)
    fields = next(reader, [])
    if not all(f.strip() for f in fields) or len(set(fields)) != len(fields) or key not in fields:
        raise ValueError(f"Expected unique column names including {key} in {file.name}.")
    index = fields.index(key)

    def rows():
        for row in reader:
            if len(row) != len(fields) or not row[index].strip():
                raise ValueError(f"Invalid fields or empty key in {file.name} on line {reader.line_num}.")
            yield row[index], row
    return fields, rows()


def _join(args, out):
    with _read(args.right) as source:
        fields, rows = _table(source, args.key)
        extra = [name for name in fields if name != args.key]
        index = fields.index(args.key)
        lookup = {}
        for key, row in rows:
            if key in lookup:
                raise ValueError(f"Duplicate right-table key: {key}")
            lookup[key] = row[:index] + row[index+1:]
    with _read(args.input) as source:
        fields, rows = _table(source, args.key)
        overlap = set(fields).intersection(extra)
        if overlap:
            raise ValueError("Rename overlapping non-key columns: " + ", ".join(sorted(overlap)))
        writer = csv.writer(out, delimiter="\t", lineterminator="\n")
        writer.writerow(fields + extra)
        missing = [""] * len(extra)
        for key, row in rows:
            writer.writerow(row + lookup.get(key, missing))


def run(args):
    try:
        with _output(args.output) as out:
            (_join if args.utility == "table-join" else _fasta)(args, out)
    except (ValueError, OSError, EOFError, csv.Error) as exc:
        raise SystemExit(f"{args.utility}: {exc}") from None
