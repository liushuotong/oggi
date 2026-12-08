import gzip
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import oggi
from oggi.agents.analysis_dag.plan import validate
from oggi.agents.analysis_dag.readiness import inspect_plan
from oggi.plugins import plant_reference as plugin


class Reply(io.BytesIO):
    @property
    def headers(self):
        return {"Content-Length": str(self.getbuffer().nbytes)}


class PlantReferenceTests(unittest.TestCase):
    def run_fetch(self, root, coords):
        prefix = "Example_plant.Assembly1"
        gene_fasta = b">iso1 gene:G1\nAAA\n>iso2 gene:G1\nMMMM\n>iso3 gene:G2\nKKK\n"
        urls = {
            "pep": f'<a href="{prefix}.pep.all.fa.gz">all</a>'.encode(),
            "search": json.dumps({"results": [{"primaryAccession": "P12345",
                "uniProtKBCrossReferences": [{"database": "Pfam", "id": "PF12345"}]}]}).encode(),
            prefix+".pep.all.fa.gz": gzip.compress(gene_fasta),
            prefix+".62.gff3.gz": gzip.compress(coords),
            "PF12345": gzip.compress(b"HMMER3/f\nACC  PF12345.7\n//\n"),
            "P12345.fasta": b">sp|P12345|REF\nMMMM\n",
        }

        def response(url):
            name = url.split("?")[0].rstrip("/").split("/")[-1]
            return Reply(urls[name])

        inp = root/"inputs"
        args = ["--species", "example_plant", "--pfam", "PF12345", "--reference", "P12345", "-o", str(inp)]
        draft = validate([{"tool": "fetch-plant", "args": args},
            {"tool": "identify", "args": ["--manifest", str(inp/"assembly_manifest.tsv"),
              "--hmm", str(inp/"family.hmm"), "--ref", str(inp/"reference.faa"), "-o", str(root/"results")]}])
        self.assertEqual(inspect_plan(draft, root)["depends_on"], [[], [1]])
        with patch.object(plugin, "response", side_effect=response):
            plugin.fetch(oggi.command_parser("fetch-plant").parse_args(args))
        return inp

    def test_matches_loci_and_publishes_inputs_together(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            coords = b"1\tens\tgene\t2\t15\t.\t+\t.\tID=gene:G1\n"
            with self.assertRaisesRegex(ValueError, "Missing gene coordinates"):
                self.run_fetch(root, coords)
            self.assertFalse((root/"inputs").exists())
            inp = self.run_fetch(root, coords+b"2\tens\tgene\t4\t10\t.\t-\t.\tID=gene:G2\n")
            self.assertIn(">G1 protein:iso2\nMMMM", (inp/"genes.faa").read_text())
            self.assertIn("1\t1\t15\tG1", (inp/"genes.bed").read_text())
            self.assertEqual(json.loads((inp/"sources.json").read_text())["protein_coding_loci"], 2)
            with self.assertRaisesRegex(ValueError, "already exists"):
                self.run_fetch(root, coords)
