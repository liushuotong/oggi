"""File arguments and help for NCBI BLAST sequence searches."""
SEARCH_COMMANDS = {"blastp", "blastn", "blastx", "tblastn"}
USAGE = ("Use -query with -subject for a single FASTA, or -db for a formatted database. "
         "Use -outfmt 6 for tabular hits. No hits is a valid result.")


def bind_files(tool, args, inputs, outputs):
    for flag, paths in (("-query", inputs), ("-subject", inputs), ("-out", outputs)):
        if flag in args:
            i = args.index(flag) + 1
            if i >= len(args):
                raise ValueError(f"{tool}: {flag} needs a filename")
            path = args[i]
            if path != "-" and path not in paths:
                paths.append(path)
