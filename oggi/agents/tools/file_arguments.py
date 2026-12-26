"""Bind unambiguous CLI data paths, preserving user-supplied declarations for other forms."""
from pathlib import Path

def native(tool, args, inputs, outputs):
    from oggi.plugins.native_reports import PARSERS
    if tool in PARSERS:
        inputs.append(args.input)
        outputs.append(args.output)
        return
    if tool == "genome-library":
        outputs.append(args.output)
        return
    if tool == "tbtools-plugin":
        inputs.extend(args.input)
        outputs.append(args.output)
        return
    from oggi.plugins import rust_suite
    if tool in rust_suite.TOOLS:
        inputs.extend(rust_suite.sources(args))
        outputs.append(args.output)
        return
    if tool == "research":
        from ..research.command import validate
        validate(args)
        if args.operation == "start":
            inputs.append(args.data)
    fields = {
        'family-counts': ('members', 'clusters', 'assessed_manifest', 'panel_manifest'),
        'figure': ('input',), 'tbtools-heatmap': ('matrix',),
        'busco': ('input', 'manifest'), 'species-tree': ('manifest', 'busco_dir'),
        'cdhit': ('i', 'assembly_map'), 'mmseqs': ('input', 'assembly_map'),
        'orthofinder': ('input', 'results_dir', 'species_tree'),
        'mcscanx': ('gff_dir', 'genome_dir'), 'wgdi': ('pep_dir', 'bed_dir'),
        'cluster': ('gene_tree', 'constraints', 'similarity', 'evaluation_distances',
                    'evaluation_alignment', 'evaluation_features', 'evaluation_graph', 'config',
                    'proteomes', 'orthofinder_results', 'seq'),
    }
    inputs.extend(getattr(args, name) for name in fields.get(tool, ()) if getattr(args, name))
    if tool in ('figure', 'tbtools-heatmap'):
        from oggi.plugins.figures import output_path
        source, kind = (args.input, args.kind) if tool == 'figure' else (args.matrix, tool)
        outputs.append(str(output_path(source, kind, args.output)))
    elif tool == 'paper-tables':
        # The DOI identifies a remote article. This command has no local input files.
        inputs.clear()
        outputs.extend(str(Path(args.output) / name) for name in ('catalog.json', 'tables.json', 'article.html'))
    elif tool == 'compare-loci':
        inputs.append(args.tables)
        inputs.extend(str(Path(args.identify) / name) for name in ('gene_to_assembly.tsv', 'locus_evidence.tsv'))
        outputs.append(args.output)
    elif tool == 'family-counts':
        outputs.append(args.output)
    elif tool == 'busco':
        # An ODB dataset identifier can be downloaded, whereas a path denotes a local dataset.
        if '/' in args.lineage or args.lineage in ('.', '..'):
            inputs.append(args.lineage)
        outputs.append(str(Path(args.output) / 'busco_manifest.tsv'))
    elif tool == 'species-tree':
        outputs.append(str(Path(args.output) / 'run_summary.json'))
        if args.stop_after == 'tree':
            directory = ('05_astral' if args.strategy == 'astral' else
                         '05_iqtree' if args.tree_method == 'iqtree' else '05_fasttree')
            outputs.append(str(Path(args.output) / directory / 'species_tree.treefile'))
    elif tool == 'wgdi':
        outputs.append(str(Path(args.out_dir) / 'wgdi_all_vs_all.anchors.tsv'))
    elif tool == 'cdhit':
        outputs.extend([args.o, args.o + '.clstr', args.out_tsv or args.o + '.clstr.tsv'])
    elif tool == 'mmseqs':
        if args.mode == 'easy-search':
            if args.target:
                inputs.append(args.target)
            outputs.append(args.output)
        else:
            outputs.extend([args.output + '_cluster.tsv', args.output + '.long.tsv'])

def external(tool, args, inputs, outputs):
    """Handle documented file flags and mandatory positionals; leave indices and prefixes opaque."""
    consumed = set()

    def flags(names, paths, *, accept=lambda _: True):
        for i, token in enumerate(args):
            name, sep, attached = token.partition('=')
            if name not in names.split():
                continue
            if sep:
                val = attached
            elif i + 1 < len(args) and (args[i + 1] == '-' or not args[i + 1].startswith('-')):
                consumed.add(i + 1)
                val = args[i + 1]
            else:
                raise ValueError(f'{tool}: {name} needs a value')
            if val and val != '-' and accept(val):
                paths.append(val)
    def skip_values(names):
        # These switches can terminate a valid stdin-based command, e.g. FastTree -seed 42.
        for i, token in enumerate(args[:-1]):
            if token in names.split():
                consumed.add(i + 1)

    def trailing(count):
        # Tools below put data paths at the end of the native command after options.
        tail = args[-count:]
        if len(tail) != count or any(i in consumed for i in range(len(args)-count,len(args))):
            return []
        if any(v.startswith('-') and v != '-' for v in tail):
            return []
        return tail
    def bind(paths, vals):
        paths.extend(v for v in vals if v != '-')

    if tool == 'mafft':
        flags('--add --addprofile --addfull --addfragments --addlong --seed --seedtable --treein --aamatrix --textmatrix', inputs)
        bind(inputs, trailing(1))
    elif tool == 'trimal':
        flags('-in -compareset -backtrans', inputs)
        flags('-out -htmlout', outputs)
    elif tool == 'iqtree':
        flags('-s --seq -te -t', inputs, accept=lambda s: s not in ('BIONJ','PARS','RANDOM'))
    elif tool == 'FastTree':
        skip_values('-seed -n -boot -spr -sprlength -mlacc -cat -topm -close -refresh -constraintWeight -nni -mlnni')
        flags('-intree -intree1 -constraints', inputs)
        flags('-out -log', outputs)
        bind(inputs, trailing(1))
    elif tool in ('hmmsearch','hmmscan','hmmbuild','hmmpress'):
        flags('-o --tblout --domtblout --pfamtblout -A -O', outputs)
        if tool == 'hmmpress':
            bind(inputs, trailing(1))
        else:
            pos = trailing(2)
            if len(pos) == 2:
                bind(outputs if tool == 'hmmbuild' else inputs, pos[:1])
                bind(inputs, pos[1:])
    elif tool == 'makeblastdb':
        if not any(x.lower() == 'blastdb' for x in args):
            flags('-in', inputs)
    elif tool == 'diamond' and args:
        if args[0] == 'makedb':
            flags('--in', inputs)
            flags('--db -d', outputs, accept=lambda s:s.endswith('.dmnd'))
        elif args[0] in ('blastp', 'blastx'):
            flags('--query -q --subject', inputs)
            flags('--db -d', inputs, accept=lambda s:s.endswith('.dmnd'))
            flags('--out -o', outputs)
    elif tool == 'meme' and args and not args[0].startswith('-'):
        inputs.append(args[0])
    elif tool == 'MCScanX' and len(args) == 1 and not args[0].startswith('-'):
        prefix = args[0]
        inputs.extend([prefix+'.gff',prefix+'.blast'])
        outputs.append(prefix+'.collinearity')
