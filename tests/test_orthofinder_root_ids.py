"""OrthoFinder's final N0.ids.tsv is a root HOG table with numeric gene IDs."""
import tempfile
import unittest
from pathlib import Path
from oggi.orthology import orthofinder as of


class RootIdsTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory(); self.addCleanup(td.cleanup)
        self.d = Path(td.name); self.w = self.d/'WorkingDirectory'; self.w.mkdir()
        self.n = self.w/'N0.ids.tsv'
        self.n.write_text('HOG\tOG\tGene Tree Parent Clade\tA\tB\nN0.HOG1\tOG1\tn11\t0_0\t1_1\n')
        (self.w/'SpeciesIDs.txt').write_text('0: A.fa\n1: B.fa\n')
        (self.w/'SequenceIDs.txt').write_text('0_0: p0 note\n1_1: p1\n1_2: unassigned\n')
        (self.d/'Orthogroups').mkdir(); self.named=self.d/'Orthogroups/Orthogroups.tsv'
        self.named.write_text('Orthogroup\tA\tB\nOG1\tp0\tp1\n')
        self.public=self.d/'Phylogenetic_Hierarchical_Orthogroups';self.public.mkdir()

    def test_root_membership_metadata_and_unassigned_genes(self):
        self.assertIn('N0', of.available_hog_levels(self.d))
        d = of.parse_hogs(self.d, detailed=True)
        self.assertEqual(set(zip(d.gene_ID, d.assembly_ID)), {('p0','A'),('p1','B')})
        self.assertEqual(set(d.ogg_cluster), {'N0.HOG1'})
        self.assertEqual(set(d['Gene Tree Parent Clade']), {'n11'})
        self.assertEqual(set(d.Orthogroup), {'OG1'})
        self.assertNotIn('unassigned', set(d.gene_ID))

    def test_rejects_wrong_species_or_absent_mapping(self):
        for original,new in [('0_0','1_1'),('0_0','0_9')]:
            with self.subTest(new=new):
                s=self.n.read_text(); self.n.write_text(s.replace(original,new))
                with self.assertRaises(ValueError): of.parse_hogs(self.d)
                self.n.write_text(s)

    def test_disagrees_with_published_gene_names(self):
        self.named.write_text('Orthogroup\tA\tB\nOG1\tunrelated\tp1\n')
        with self.assertRaises(ValueError): of.parse_hogs(self.d)

    def test_named_result_wins_and_first_pass_is_never_used(self):
        (self.public/'N0.tsv').write_text('HOG\tOG\tA\nN0.real\tOG1\tnamed_gene\n')
        self.assertEqual(of.parse_hogs(self.d).gene_ID.tolist(), ['named_gene'])
        (self.public/'N0.tsv').unlink()
        self.n.rename(self.w/'N0_mcl.ids.tsv')
        with self.assertRaises(FileNotFoundError): of.parse_hogs(self.d)

    def test_missing_sequence_map_names_the_file_and_does_not_use_OG_as_root(self):
        (self.w/'SequenceIDs.txt').unlink()
        self.assertNotIn('N0', of.available_hog_levels(self.d))
        with self.assertRaisesRegex(FileNotFoundError, 'SequenceIDs.txt'):
            of.parse_hogs(self.d)

    def test_ambiguous_spelling_rejected_and_shared_names_checked_by_species(self):
        self.named.write_text('Orthogroup\tA\tB\nOG1\tp0, p0_note\tp1\n')
        with self.assertRaisesRegex(ValueError, 'no unique published name'):
            of.parse_hogs(self.d)
        self.named.write_text('Orthogroup\tA\tB\nOG1\tA_p0\tp1\n')
        self.assertEqual(set(of.parse_hogs(self.d).gene_ID), {'A_p0', 'p1'})

    def test_cache_hashes_all_four_root_inputs(self):
        from argparse import Namespace
        from oggi.clustering.cli import input_hashes
        keys = ('input','gene_map','tree','gene_tree','collinear_pairs','constraints','similarity',
                'evaluation_distances','evaluation_alignment','config','proteomes')
        args = Namespace(**dict.fromkeys(keys), orthofinder_results=str(self.d), hog_level='N0')
        paths = of.hog_source_files(self.d, 'N0')
        original = input_hashes(args)
        self.assertEqual(set(original), {str(p.resolve()) for p in paths})
        seq = self.w/'SequenceIDs.txt'
        seq.write_text(seq.read_text().replace('p1','newgene'))
        self.assertNotEqual(original[str(seq.resolve())], input_hashes(args)[str(seq.resolve())])
