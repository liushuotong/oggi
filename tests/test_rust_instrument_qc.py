"""Allowlisted ABIF instrument metrics and independent quality review."""
import csv
import gzip
import struct
from unittest import TestCase
from zipfile import ZipFile
import test_rust_single_review as single


def fixture(q20=3, status=b"Pass", extra=(), omit=(), scores=(10,20,30,40), crl=b"Check", trace=b"Fail"):
    tags = [(b"PBAS",2,2,b"N"*len(scores)), (b"PCON",2,2,bytes(scores)),
            (b"SMPL",1,19,b"private-note\0")]
    for name, value, label in [(b"QV20",q20,status),(b"CRLn",3,crl),(b"TrSc",25,trace)]:
        tags.extend([(name,1,5,struct.pack(">i",value)),(name,2,19,label+b"\0")])
    tags = [t for t in tags if t[:2] not in omit] + list(extra)

    def directory(n,idx,kind,width,count,offset):
        return struct.pack(">4sIHHIIII",n,idx,kind,width,count,width*count,offset,0)

    start = 128
    header = (b"ABIF\0e"+directory(b"tdir",1,1023,28,len(tags),start)).ljust(start,b"\0")
    data = b""
    for name,idx,kind,raw in tags:
        width = 4 if kind == 5 else 1
        address = int.from_bytes(raw.ljust(4,b"\0"),"big") if len(raw)<=4 else start+28*len(tags)+len(data)
        header += directory(name,idx,kind,width,len(raw)//width,address)
        if len(raw)>4:
            data += raw
    return header+data


class Instrument(TestCase):
    setUp = single.SingleReview.setUp
    call = single.SingleReview.call

    def read(self, raw, *opts):
        self.source.write_bytes(gzip.compress(raw))
        report = self.call(self.source, "--instrument-qc", *opts)
        row, = csv.DictReader(report["instrument.tsv"].decode().splitlines(),delimiter="\t")
        return row,report

    def test_metrics(self):
        row, report = self.read(fixture())
        self.assertEqual((row["source"],row["crl"],row["trace_score"]),("abif","3","25"))
        self.assertEqual((row["crl_status"],row["qv20_status"],row["trace_status"]),("Check","Pass","Fail"))
        self.assertEqual((row["comparison"],row["counted_q20"]),("match","3"))
        self.assertTrue(all(b"private-note" not in data for data in report.values()))

    def test_independent(self):
        opts = ["--single-review","--quality-cutoff","30","--review-min-percent","75","--hide-names"]
        row, result = self.read(fixture(q20=1),*opts)
        self.assertEqual((row["comparison"],row["oggi"]),("different","review"))
        base = self.call(self.source,*opts)
        for key in ("review.tsv","summary.tsv","samples.tsv"):
            self.assertEqual(base[key],result[key])
        self.assertNotIn("instrument.tsv",base)

    def test_missing(self):
        row,_ = self.read(single.abif([20,21,22]))
        self.assertEqual(row["source"],"not_recorded")
        row,_ = self.read(fixture(omit=[(b"QV20",1)]))
        self.assertEqual((row["source"],row["comparison"]),("partial","unavailable"))

    def test_bad_flags(self):
        for status in [b"X",b"Fail!",b"<svg>",b"Pass\0"]:
            row,report = self.read(fixture(status=status))
            self.assertEqual(row["qv20_status"],"invalid")
            self.assertNotIn(b"<svg>",report["instrument.html"])

    def test_bad_numeric(self):
        for raw in [fixture(-1),fixture(extra=[(b"QV20",1,5,b"\0"*4)])]:
            row,_ = self.read(raw)
            self.assertEqual((row["source"],row["qv20"]),("invalid_fields","invalid"))

    def test_offsets(self):
        for offset in [0,128,0xFFFFFFFF]:
            raw = bytearray(fixture())
            pos = raw.index(b"CRLn\0\0\0\2")
            struct.pack_into(">I",raw,pos+20,offset)
            row,_ = self.read(raw)
            self.assertEqual(row["crl_status"],"invalid")

    def test_mixed(self):
        source = self.d/"data.zip"
        with ZipFile(source,"w") as z:
            z.writestr("a.ab1",fixture())
            z.writestr("b.qual",">private-note\n22 33\n")
            z.writestr("c.abi",b"corrupt")
        result = self.call(source,"--instrument-qc","--hide-names","--allow-partial")
        rows = list(csv.DictReader(result["instrument.tsv"].decode().splitlines(),delimiter="\t"))
        self.assertEqual([r["source"] for r in rows],["abif","qual","unreadable"])
        self.assertIn(b"instrument.html",result["index.html"])

    def test_recheck(self):
        _,result = self.read(fixture(),"--single-review")
        saved = self.d/"saved.zip"
        with ZipFile(saved,"w") as z:
            for key,data in result.items():
                z.writestr(key,data)
        self.assertNotIn("instrument.tsv",self.call(saved,"--recheck-report"))
        for path,opts in [(saved,["--recheck-report"]),(self.d/"x.qual",[])]:
            if not path.exists():
                path.write_text(">x\n20 40\n")
            with self.assertRaises(SystemExit):
                self.call(path,"--instrument-qc",*opts)


class ReviewQueue(TestCase):
    setUp = single.SingleReview.setUp
    call = single.SingleReview.call
    pack = single.SingleReview.pack

    @staticmethod
    def parse(report):
        return list(csv.DictReader(report["triage.tsv"].decode().splitlines(), delimiter="\t"))

    def classify(self, *opts, **kwargs):
        raw = fixture(crl=b"Pass", trace=b"Pass", **kwargs)
        self.source.write_bytes(gzip.compress(raw))
        report = self.call(self.source, "--instrument-qc", *opts)
        row, = self.parse(report)
        return row

    def test_no_implicit_clear(self):
        for opts in ([], ["--single-review"]):
            row = self.classify(*opts)
            self.assertEqual((row["priority"], row["agreement"]), ("incomplete", "not_comparable"))
            self.assertEqual(row["reasons"], "no_rules")

    def test_agreement(self):
        opts = ["--single-review", "--review-min-percent", "75", "--quality-cutoff", "20"]
        row = self.classify(*opts)
        self.assertEqual((row["priority"], row["reasons"], row["agreement"]), ("clear", "", "agree"))
        row = self.classify(*opts, q20=2)
        self.assertEqual((row["priority"], row["reasons"], row["agreement"]),
                         ("review", "q20_mismatch", "agree"))

    def test_conflicts(self):
        opts = ["--single-review", "--review-min-percent", "75", "--quality-cutoff", "20"]
        for status, priority in [(b"Fail", "urgent"), (b"Check", "review")]:
            row = self.classify(*opts, status=status)
            self.assertEqual((row["priority"], row["agreement"]), (priority, "disagree"))
        row = self.classify("--single-review", "--review-min-percent", "100", "--quality-cutoff", "20")
        self.assertEqual((row["priority"], row["reasons"], row["agreement"]),
                         ("review", "oggi_review", "disagree"))

    def test_incomplete(self):
        opts = ["--single-review", "--review-min-percent", "1"]
        for kwargs in [dict(status=b"???"), dict(omit=[(b"QV20",1)]), dict(omit=[(b"TrSc",2)])]:
            row = self.classify(*opts, **kwargs)
            self.assertEqual((row["priority"], row["agreement"]), ("incomplete", "not_comparable"))

    def test_queue_order_and_masking(self):
        items = [("a.ab1", fixture(crl=b"Pass", trace=b"Pass")),
                 ("b.ab1", fixture(q20=2)), ("c.abi", b"bad"),
                 ("d.qual", b">private-note\n30 31\n"),
                 ("e.ab1", fixture(trace=b"Pass"))]
        archive = self.pack(items)
        opts = ["--hide-names", "--allow-partial", "--quality-cutoff", "20", "--review-min-percent", "75"]
        report = self.call(archive, "--instrument-qc", *opts)
        rows = self.parse(report)
        self.assertEqual([r["priority"] for r in rows], ["unreadable", "urgent", "review", "incomplete", "clear"])
        self.assertEqual([r["sample"] for r in rows], ["S0003", "S0002", "S0005", "S0004", "S0001"])
        self.assertEqual(rows[1]["reasons"], "crl_check,trace_fail,q20_mismatch")
        base = self.call(archive, *opts)
        for name in ("summary.tsv", "samples.tsv", "review.tsv"):
            self.assertEqual(report[name], base[name])
        for name in ("instrument.html", "triage.tsv"):
            for label in [b"private-note", b"a.ab1", b"c.abi"]:
                self.assertNotIn(label, report[name])
