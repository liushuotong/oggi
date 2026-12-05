"""Sequence similarity and profile searches. Versions and command arguments follow the installed executable."""

EXTERNAL = {
    "makeblastdb": ('Build a protein or nucleotide BLAST database', '-help', None),
    "blastp": ('Search protein queries against a protein database or subject', '-help', None),
    "blastn": ('Search nucleotide queries against nucleotide sequences', '-help', None),
    "blastx": ('Search translated nucleotide queries against proteins', '-help', None),
    "tblastn": ('Search protein queries against translated nucleotide sequences', '-help', None),
    "diamond": ('Fast protein homology search and database construction', 'help', 'diamond'),
    "hmmsearch": ('Search proteins with a profile HMM', '-h', 'hmmer'),
    "hmmscan": ('Scan proteins against a profile HMM database', '-h', 'hmmer'),
    "hmmbuild": ('Build a profile HMM from an alignment', '-h', 'hmmer'),
    "hmmpress": ('Prepare a profile HMM database for hmmscan', '-h', 'hmmer'),
}
