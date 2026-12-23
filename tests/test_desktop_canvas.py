import io
import tempfile
import threading
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from hashlib import md5
from oggi.plugins import genome_library as library
from oggi.agents.llm.context import ModelContext


class LibraryTests(TestCase):
    def test_cache_and_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(library,"root",return_value=Path(tmp)):
            row=dict(family="Poaceae",accession="GCF_034140825.1",species="test")
            content=b"temporary data"
            urls={k:(k,md5(content,usedforsecurity=False).hexdigest()) for k in library._FILES}
            with patch.object(library,"files",return_value=urls),patch.object(library,"urlopen",side_effect=lambda *a,**k:io.BytesIO(b"wrong")):
                with self.assertRaises(ValueError):library.fetch(row,threading.Event())
                self.assertEqual(library.stored(),[])
            with patch.object(library,"files",return_value=urls),patch.object(library,"urlopen",side_effect=lambda *a,**k:io.BytesIO(content)) as opener:
                library.fetch(row,threading.Event())
                library.fetch(row,threading.Event())
                self.assertEqual(opener.call_count,3)
                self.assertEqual(library.stored()[0]["accession"],row["accession"])

    def test_query_and_plant_scope(self):
        plant={"taxonomy_nodes":[{"taxonomy":{"tax_id":4479,"lineage":[33090],"rank":"FAMILY","organism_name":"Poaceae"}}]}
        entry={"accession":"GCF_000000123.1","annotation_info":{"name":"test"},"organism":{"organism_name":"Example"}}
        with patch.object(library,"_json",side_effect=[plant,{"reports":[entry]}]),patch.object(library.time,"sleep"):
            self.assertEqual(library.lookup("禾本科")[0]["family"],"Poaceae")
        with patch.object(library,"_json",return_value={}):
            with self.assertRaises(ValueError):library.lookup("Unrecognized")

    def test_context_counts_without_text(self):
        ctx=ModelContext()
        ctx.pending=[dict(role="user",content="sensitive")]
        stats=ctx.details(ctx.pending)
        self.assertNotIn("sensitive",str(stats))
        self.assertGreater(stats["estimated"]["messages"],0)
        self.assertIsNone(stats["latest_input"])
