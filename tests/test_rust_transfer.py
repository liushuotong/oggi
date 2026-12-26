"""Offline integration. Test doubles capture exact download arguments."""

import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch
from zipfile import ZipFile

from oggi import command_parser
from oggi.agents.analysis_dag.plan import validate
from oggi.agents.execution.executor import execute
from oggi.plugins.rust_suite import TRANSFER
from oggi.plugins.rust_tables import executable

CASES = {
    "plugin-status": "--input inventory.tsv -o status.html",
    "paper-fetch": "--input papers.txt -o papers.zip",
    "video-fetch": "--input video.txt -o video.zip",
    "slides-export": "--input slides.pptx --dpi 72 -o slides.zip",
}


def fixtures(root):
    (root / "papers.txt").write_text("1706.03762\n1706.03762\n")
    (root / "video.txt").write_text("https://www.youtube.com/watch?v=example0001\n")
    if not (root / "inventory.tsv").exists():
        (root / "inventory.tsv").write_text(
            "原行\t编号\t插件\t状态\tRust 命令\t说明\n71\tP00512\tA\t待核\t\t待核\n94\tP00512\tB\t部分\tintron-gxf\tA < B & C\n"
        )


@unittest.skipUnless(executable(), "build oggi-tables first")
class Transfer(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(prefix="离线 8 ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        fixtures(self.root)

    def call(self, k, fetch=False):
        args = command_parser(k).parse_args(
            CASES[k].split() + (["--fetch"] if fetch else [])
        )
        for key in ("input", "output"):
            setattr(args, key, str(self.root / getattr(args, key)))
        args.func(args)
        return Path(args.output)

    def status_rows(self, commands):
        import csv

        path = self.root / "inventory.tsv"
        path.write_text(
            "原行\t编号\t插件\t状态\tRust 命令\t说明\n"
            + "".join(
                f"{n}\tP0001\tdemo\t核心\t{cmd}\t说明\n"
                for n, cmd in enumerate(commands, 1)
            )
        )
        args = command_parser("plugin-status").parse_args(
            ["--input", str(path), "-o", str(self.root / "report.tsv")]
        )
        args.func(args)
        with (self.root / "report.tsv").open() as f:
            return list(csv.DictReader(f, delimiter="\t"))

    def test_status_routes(self):
        rows = self.status_rows(
            [
                "slides-export",
                "ena-transfer",
                "bed-intersect",
                "r-packages",
                "",
                "unknown",
                "plugin-status",
            ]
        )
        self.assertEqual(
            [r["实现方式"] for r in rows],
            [
                "可选后端",
                "可选后端",
                "Rust 本地处理",
                "运行环境检查",
                "未接入",
                "未注册",
                "待核对",
            ],
        )
        self.assertEqual(rows[1]["外部程序"], "ascp curl")
        self.assertEqual(rows[2]["外部程序"], "")

    def test_status_absent(self):
        with patch("oggi.plugins.rust_suite.resolve_program", return_value=None):
            rows = self.status_rows(
                [
                    "bwa-map",
                    "fimo-summary",
                    "lens-compare",
                    "volcano-plot",
                    "delta-view",
                ]
            )
        self.assertEqual(rows[0]["未找到"], "bwa-mem2")
        self.assertTrue(all(not row["外部程序"] for row in rows[1:]))

    def test_status_same_command(self):
        rows = self.status_rows(["ena-transfer", "ena-transfer"])
        self.assertEqual(rows[0]["触发条件"], rows[1]["触发条件"])
        self.assertIn("--fetch", rows[0]["触发条件"])
        self.assertIn('data-mode="可选后端"', self.call("plugin-status").read_text())

    def test_status_registry(self):
        from oggi.agents.tools.registry import names
        from oggi.plugins.rust_suite import BACKEND_ROUTES, LOCAL_ROUTES

        self.assertFalse(set(LOCAL_ROUTES).intersection(BACKEND_ROUTES))
        self.assertEqual(len(LOCAL_ROUTES), len(set(LOCAL_ROUTES)))
        self.assertTrue(set(LOCAL_ROUTES).union(BACKEND_ROUTES).issubset(names()))

    def native_slides(
        self,
        *,
        edit=lambda s: s,
        alpha=255,
        mode="native",
        media=None,
        target="../media/page.png",
        asset="page.png",
        macro=False,
        duplicate=False,
        no_rels=False,
    ):
        import struct
        import warnings
        import zlib

        def chunk(tag, data):
            return (
                struct.pack(">I", len(data))
                + tag
                + data
                + struct.pack(">I", zlib.crc32(tag + data))
            )

        png = (
            b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes([0, 12, 34, 56, alpha])))
            + chunk(b"IEND", b"")
        )
        src = self.root / "slides.pptx"
        with warnings.catch_warnings(), ZipFile(src, "w") as z:
            warnings.simplefilter("ignore", UserWarning)
            z.writestr(
                "ppt/presentation.xml",
                '<p:presentation><p:sldIdLst><p:sldId r:id="p"/></p:sldIdLst><p:sldSz cx="914400" cy="457200"/></p:presentation>',
            )
            z.writestr(
                "ppt/_rels/presentation.xml.rels",
                '<Relationships><Relationship Type="test/slide" Id="p" Target="slides/slide4.xml"/></Relationships>',
            )
            z.writestr(
                "ppt/slides/slide4.xml",
                edit(
                    '<p:sld><p:cSld><p:spTree><p:pic><p:blipFill><a:blip r:embed="i"/><a:stretch><a:fillRect/></a:stretch></p:blipFill><p:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="914400" cy="457200"/></a:xfrm><a:prstGeom prst="rect"/></p:spPr></p:pic></p:spTree></p:cSld></p:sld>'
                ),
            )
            if not no_rels:
                z.writestr(
                    "ppt/slides/_rels/slide4.xml.rels",
                    f'<Relationships><Relationship Type="test/image" Id="i" Target="{target}"/></Relationships>',
                )
            z.writestr("ppt/media/" + asset, media or png)
            if macro:
                z.writestr("ppt/vbaProject.bin", b"x")
            if duplicate:
                z.writestr("ppt/media/page.png", png)
        args = command_parser("slides-export").parse_args(
            [
                "--input",
                str(src),
                "--render",
                mode,
                "--dpi",
                "72",
                "-o",
                str(self.root / "result.zip"),
            ]
        )
        with patch(
            "oggi.plugins.rust_suite.resolve_program",
            side_effect=AssertionError("native mode called external backend"),
        ):
            args.func(args)

    def layer_pixels(self, edit=lambda s: s, **kwargs):
        from io import BytesIO

        from PIL import Image

        self.native_slides(edit=edit, mode="layers", **kwargs)
        with ZipFile(self.root / "result.zip") as z:
            self.assertIn(b"/Image", z.read("slides.pdf"))
            return Image.open(BytesIO(z.read("page-001.png"))).convert("RGB")

    @staticmethod
    def group_slide(xml, attrs="", off=(0, 0), size=(914400, 457200), origin=(0, 0)):
        transform = (
            f'<a:xfrm {attrs}><a:off x="{off[0]}" y="{off[1]}"/>'
            f'<a:ext cx="{size[0]}" cy="{size[1]}"/>'
            f'<a:chOff x="{origin[0]}" y="{origin[1]}"/>'
            '<a:chExt cx="914400" cy="457200"/></a:xfrm>'
        )
        start = f"<p:grpSp><p:grpSpPr>{transform}</p:grpSpPr>"
        return xml.replace("<p:spTree>", "<p:spTree>" + start).replace(
            "</p:spTree>", "</p:grpSp></p:spTree>"
        )

    @staticmethod
    def solid(kind="rect", color="FF0000", opacity=100000):
        return (
            '<p:sp><p:spPr><a:xfrm><a:off x="0" y="0"/>'
            '<a:ext cx="914400" cy="457200"/></a:xfrm>'
            f'<a:prstGeom prst="{kind}"><a:avLst/></a:prstGeom>'
            f'<a:solidFill><a:srgbClr val="{color}"><a:alpha val="{opacity}"/>'
            '</a:srgbClr></a:solidFill><a:ln><a:noFill/></a:ln></p:spPr></p:sp>'
        )

    def preset_image(self, name, attrs="", guides="", group=""):
        shape = self.solid(name).replace("<a:xfrm>", f"<a:xfrm {attrs}>")
        shape = shape.replace("<a:avLst/>", f"<a:avLst>{guides}</a:avLst>")

        def edit(xml):
            xml = xml[:xml.index("<p:pic>")] + shape + xml[xml.index("</p:spTree>"):]
            return self.group_slide(xml, group) if group else xml

        img = self.layer_pixels(edit, no_rels=True)
        (self.root / "result.zip").unlink()
        return img

    def test_flowchart_aliases(self):
        for name, source in [("Process", "rect"), ("Connector", "ellipse"),
                             ("Decision", "diamond"), ("Extract", "triangle")]:
            with self.subTest(name=name):
                self.assertEqual(self.preset_image("flowChart"+name).tobytes(),
                                 self.preset_image(source).tobytes())

    def test_preset_mirrors(self):
        from PIL.Image import Transpose
        for a, b, transform in [
            ("leftArrow","rightArrow",Transpose.FLIP_LEFT_RIGHT),
            ("upArrow","downArrow",Transpose.FLIP_TOP_BOTTOM),
            ("flowChartMerge","triangle",Transpose.FLIP_TOP_BOTTOM),
        ]:
            self.assertEqual(self.preset_image(a).tobytes(),
                             self.preset_image(b).transpose(transform).tobytes())

    def test_double_arrows(self):
        for name in ("leftRightArrow", "upDownArrow"):
            img=self.preset_image(name)
            self.assertEqual(img.getpixel((36,18)),(255,0,0))
            self.assertEqual(img.getpixel((0,0)),(255,255,255))
            self.assertEqual(img.tobytes(), self.preset_image(name,'flipH="1" flipV="1"').tobytes())

    def test_adjusted_triangle(self):
        guide='<a:gd name="adj" fmla="val 0"/>'
        self.assertEqual(self.preset_image("triangle", guides=guide).tobytes(),
                         self.preset_image("rtTriangle").tobytes())
        self.assertEqual(self.preset_image("triangle",'flipH="1"',guide).tobytes(),
                         self.preset_image("rtTriangle",group='flipH="1"').tobytes())

    def test_adjusted_arrow(self):
        guides='<a:gd name="adj1" fmla="val 25000"/><a:gd name="adj2" fmla="val 100000"/>'
        img=self.preset_image("rightArrow", guides=guides)
        self.assertEqual(img.getpixel((12,11)),(255,255,255))
        self.assertEqual(img.getpixel((12,18)),(255,0,0))
        self.assertEqual(img.getpixel((40,5)),(255,0,0))

    def test_rounded_corners(self):
        default=self.preset_image("roundRect")
        self.assertEqual(default.getpixel((0,0)),(255,255,255))
        self.assertEqual(default.getpixel((7,0)),(255,0,0))
        guide='<a:gd name="adj" fmla="val 0"/>'
        self.assertEqual(self.preset_image("roundRect",guides=guide).tobytes(),
                         self.preset_image("rect").tobytes())

    def test_preset_interiors(self):
        for name in ("parallelogram","trapezoid","hexagon","chevron","homePlate",
                     "flowChartTerminator","flowChartManualOperation","flowChartPreparation",
                     "flowChartOffpageConnector","flowChartInputOutput"):
            img=self.preset_image(name)
            self.assertEqual(img.getpixel((36,18)),(255,0,0))
            self.assertGreater(len(img.getcolors()),1)

    def test_reject_preset_guides(self):
        guide='<a:gd name="adj" fmla="val 30000"/>'
        for g in [guide+guide,guide.replace("val 30000","+- x 0 y"),
                  guide.replace("adj","adj2"),guide.replace("30000","nan")]:
            with self.subTest(g=g), self.assertRaises(SystemExit):
                self.preset_image("triangle",guides=g)
            self.assertFalse((self.root / "result.zip").exists())

    @staticmethod
    def slide_run(text, color="000000", bold=0):
        return (
            f'<a:r><a:rPr sz="1000" b="{bold}"><a:solidFill>'
            f'<a:srgbClr val="{color}"/></a:solidFill></a:rPr>'
            f"<a:t>{text}</a:t></a:r>"
        )

    def label_image(
        self, runs, align="ctr", anchor="ctr", fill=False, edit=lambda s: s
    ):
        shape = self.solid()
        if not fill:
            shape = (
                shape[: shape.index("<a:solidFill>")]
                + "<a:noFill/>"
                + shape[shape.index("<a:ln>") :]
            )
        body = (
            f'<p:txBody><a:bodyPr anchor="{anchor}" lIns="0" tIns="0" bIns="0" rIns="0"/>'
            f'<a:lstStyle/><a:p><a:pPr algn="{align}"/>{runs}</a:p></p:txBody>'
        )
        shape = edit(shape.replace("</p:sp>", body + "</p:sp>"))
        img = self.layer_pixels(
            lambda s: s[: s.index("<p:pic>")] + shape + s[s.index("</p:spTree>") :],
            no_rels=True,
        )
        (self.root / "result.zip").unlink()
        return img

    def test_label_anchors(self):
        from PIL import ImageChops, Image

        coords = []
        for align, anchor in [("l", "t"), ("ctr", "ctr"), ("r", "b")]:
            img = self.label_image(self.slide_run("AB"), align, anchor)
            coords.append(
                ImageChops.difference(
                    img, Image.new("RGB", img.size, "white")
                ).getbbox()
            )
        for a, b in zip(coords, coords[1:]):
            self.assertLess(a[0], b[0])
            self.assertLess(a[1], b[1])

    def test_label_escapes(self):
        a = self.label_image(self.slide_run("A&amp;B"))
        b = self.label_image(self.slide_run("A&#38;B"))
        self.assertEqual(a.tobytes(), b.tobytes())

    def test_label_multirun(self):
        img = self.label_image(
            self.slide_run("RED", "FF0000") + self.slide_run("BLUE", "0000FF", 1)
        )
        colors = [p for _, p in img.getcolors(4096)]
        self.assertTrue(any(r == 255 and b < 100 for r, g, b in colors))
        self.assertTrue(any(r < 100 and b == 255 for r, g, b in colors))

    def test_label_paragraphs(self):
        img = self.label_image(
            self.slide_run("X") + "</a:p><a:p>" + self.slide_run("Y"), "l"
        )
        self.assertGreater(len(img.crop((0, 0, 72, 18)).getcolors()), 1)
        self.assertGreater(len(img.crop((0, 18, 72, 36)).getcolors()), 1)

    def test_label_on_fill(self):
        img = self.label_image(self.slide_run("TEXT", "FFFFFF", 1), fill=True)
        self.assertEqual(img.getpixel((0, 0)), (255, 0, 0))
        self.assertTrue(any(p[1] > 190 for _, p in img.getcolors(4096)))

    def test_label_limits(self):
        for text in ("W" * 80, "x" * 8193, "&#x1f680;", "<a:t>nested</a:t>"):
            with self.subTest(text=text[:10]), self.assertRaises(SystemExit):
                self.label_image(self.slide_run(text))
            self.assertFalse((self.root / "result.zip").exists())

    def test_label_unsupported(self):
        for old, new in [
            ('sz="1000"', 'sz="1"'),
            ('b="0"', 'i="1"'),
            ('anchor="ctr"', 'vert="vert"'),
            ("a:srgbClr", "a:schemeClr"),
            ("<a:xfrm>", '<a:xfrm rot="60000">'),
        ]:
            with self.subTest(new=new), self.assertRaises(SystemExit):
                self.label_image(
                    self.slide_run("AB"), edit=lambda s: s.replace(old, new)
                )
            self.assertFalse((self.root / "result.zip").exists())

    @unittest.skipUnless(
        Path("/System/Library/Fonts/STHeiti Light.ttc").exists(), "needs local CJK font"
    )
    def test_label_chinese(self):
        img = self.label_image(
            self.slide_run("中文") + self.slide_run("标签", "000000", 1)
        )
        self.assertGreater(len(img.getcolors(4096)), 10)

    def test_shape_only(self):
        img = self.layer_pixels(lambda s: s[:s.index("<p:pic>")] + self.solid() +
                                s[s.index("</p:spTree>"):], no_rels=True)
        self.assertEqual(img.getcolors(), [(72 * 36, (255, 0, 0))])

    def test_shape_overlay(self):
        img = self.layer_pixels(lambda s: s.replace("</p:pic>", "</p:pic>" + self.solid(opacity=50000)))
        self.assertEqual(img.getpixel((40, 12)), (134, 17, 28))

    def test_shape_underlay(self):
        img = self.layer_pixels(lambda s: s.replace("<p:pic>", self.solid() + "<p:pic>"), alpha=128)
        self.assertEqual(img.getpixel((0, 0)), (133, 17, 28))

    def test_shape_ellipse(self):
        img = self.layer_pixels(lambda s: s.replace("</p:pic>", "</p:pic>" + self.solid("ellipse")))
        self.assertEqual(img.getpixel((0, 0)), (12, 34, 56))
        self.assertEqual(img.getpixel((35, 17)), (255, 0, 0))
        self.assertGreater(len(img.getcolors()), 3)
        import math
        area = sum(n * (r - 12) / 243 for r, n in enumerate(img.getchannel("R").histogram()))
        self.assertAlmostEqual(area, 36*18*math.pi, delta=5)

    def test_shape_diamond(self):
        img = self.layer_pixels(lambda s: s.replace("</p:pic>", "</p:pic>" + self.solid("diamond")))
        self.assertEqual(img.getpixel((0, 0)), (12, 34, 56))
        self.assertEqual(img.getpixel((35, 17)), (255, 0, 0))
        self.assertAlmostEqual(sum(n * (r - 12) / 243 for r, n in enumerate(img.getchannel("R").histogram())), 1296, delta=2)

    def test_shape_nested(self):
        def edit(s):
            page = s[:s.index("<p:pic>")] + self.solid("ellipse") + s[s.index("</p:spTree>"):]
            return self.group_slide(self.group_slide(page, size=(457200,457200)), 'flipH="1"')
        img = self.layer_pixels(edit)
        self.assertEqual(img.getpixel((54, 18)), (255, 0, 0))
        self.assertEqual(img.getpixel((18, 18)), (255, 255, 255))

    def test_shape_rotated(self):
        red = self.solid().replace("<a:xfrm>", '<a:xfrm rot="5400000">')
        img = self.layer_pixels(lambda s: s.replace("</p:pic>", "</p:pic>" + red))
        self.assertEqual(img.getpixel((17, 18)), (12, 34, 56))
        self.assertEqual(img.getpixel((18, 18)), (255, 0, 0))

    def test_shape_missing_image_rels(self):
        with self.assertRaises(SystemExit):
            self.native_slides(mode="layers", no_rels=True)

    def test_shape_reject_unsupported(self):
        for shape in [self.solid("star5"), self.solid(color="ABC"), self.solid(opacity=100001),
                      self.solid().replace("<a:noFill/>", "<a:solidFill/>"),
                      self.solid().replace("</p:sp>", "<p:txBody><a:p><a:r><a:t>x</a:t></a:r></a:p></p:txBody></p:sp>"),
                      self.solid().replace("a:srgbClr", "a:schemeClr"),
                      self.solid().replace("<a:avLst/>","<a:avLst><a:gd/></a:avLst>")]:
            with self.subTest(shape=shape), self.assertRaises(SystemExit):
                self.native_slides(mode="layers", edit=lambda s: s.replace("<p:pic>", shape+"<p:pic>"))
            self.assertFalse((self.root / "result.zip").exists())

    def test_group_scale_offset(self):
        img = self.layer_pixels(
            lambda s: self.group_slide(s, off=(228600, 114300), size=(457200, 228600)),
            media=self.raster_fixture(),
        )
        self.assertEqual(img.getpixel((17, 9)), (255, 255, 255))
        self.assertEqual(img.getpixel((18, 9)), (0, 0, 44))
        self.assertEqual(img.getpixel((53, 26)), (180, 90, 44))
        self.assertEqual(img.getpixel((54, 26)), (255, 255, 255))

    def test_group_origin_clip(self):
        img = self.layer_pixels(
            lambda s: self.group_slide(s, origin=(457200, 0)),
            media=self.raster_fixture(),
        )
        self.assertEqual(img.getpixel((0, 0)), (120, 0, 44))
        self.assertEqual(img.getpixel((36, 0)), (255, 255, 255))

    def test_group_rotation(self):
        img = self.layer_pixels(
            lambda s: self.group_slide(s, 'rot="5400000"'),
            media=self.raster_fixture(),
        )
        self.assertEqual(img.getpixel((18, 0)), (60, 90, 44))
        self.assertEqual(img.getpixel((53, 35)), (120, 0, 44))

    def test_group_nested(self):
        img = self.layer_pixels(
            lambda s: self.group_slide(
                self.group_slide(s, 'flipH="1"', size=(457200, 457200)), 'flipV="1" flipH="1"'
            ), media=self.raster_fixture()
        )
        self.assertEqual(img.getpixel((35, 0)), (255, 255, 255))
        self.assertEqual(img.getpixel((36, 0)), (0, 90, 44))
        self.assertEqual(img.getpixel((71, 35)), (180, 0, 44))

    def test_group_sibling_order(self):
        def edit(xml):
            grouped = self.group_slide(xml, 'flipH="1"', size=(457200, 457200))
            return xml.replace("</p:spTree>", grouped.split("<p:spTree>")[1].split("</p:spTree>")[0] + "</p:spTree>")
        img = self.layer_pixels(edit, media=self.raster_fixture())
        self.assertEqual(img.getpixel((0, 0)), (180, 0, 44))
        self.assertEqual(img.getpixel((40, 0)), (120, 0, 44))

    def test_group_invalid(self):
        for old, new in [
            ("<a:chOff", "<a:off"),
            ('<a:chExt cx="914400"', '<a:chExt cx="0"'),
            ("</p:grpSpPr>", "<a:effectLst/></p:grpSpPr>"),
            ("</p:grpSp>", "<p:sp/></p:grpSp>"),
            ("<p:grpSpPr>", '<p:grpSpPr><a:xfrm/>'),
            ("<p:grpSp>", '<p:grpSp><p:nvGrpSpPr><p:cNvPr hidden="1"/></p:nvGrpSpPr>'),
        ]:
            with self.subTest(old=old), self.assertRaises(SystemExit):
                self.native_slides(mode="layers", edit=lambda s: self.group_slide(s).replace(old, new))
            self.assertFalse((self.root / "result.zip").exists())

    def test_group_depth(self):
        def nested(s):
            for _ in range(17):
                s = self.group_slide(s)
            return s
        with self.assertRaises(SystemExit):
            self.native_slides(mode="layers", edit=nested)

    def test_layers_alpha(self):
        img = self.layer_pixels(alpha=128)
        self.assertEqual(img.getpixel((0, 0)), (133, 144, 155))

    def test_layers_position(self):
        img = self.layer_pixels(
            lambda s: s.replace('x="0"', 'x="228600"').replace(
                'cx="914400"', 'cx="457200"'
            )
        )
        for x in [0, 17, 54, 71]:
            self.assertEqual(img.getpixel((x, 10)), (255, 255, 255))
        for x in [18, 53]:
            self.assertEqual(img.getpixel((x, 10)), (12, 34, 56))

    def test_layers_overlap(self):
        def edit(s):
            layer = s[s.index("<p:pic>") : s.index("</p:pic>") + 8]
            return s.replace(
                "</p:spTree>", layer.replace('x="0"', 'x="457200"') + "</p:spTree>"
            )

        img = self.layer_pixels(edit, alpha=128)
        self.assertEqual(img.getpixel((35, 4)), (133, 144, 155))
        self.assertEqual(img.getpixel((36, 4)), (72, 89, 105))

    def test_layers_background(self):
        bg = '<p:bg><p:bgPr><a:solidFill><a:srgbClr val="0aAB1f"/></a:solidFill><a:effectLst/></p:bgPr></p:bg>'
        img = self.layer_pixels(
            lambda s: s.replace("<p:spTree>", bg + "<p:spTree>"), alpha=0
        )
        self.assertEqual(img.getpixel((5, 5)), (10, 171, 31))

    def test_layers_crop_flip(self):
        from io import BytesIO

        from PIL import Image

        pic = Image.new("RGB", (4, 2))
        for y in range(2):
            for x in range(4):
                pic.putpixel((x, y), (x * 60, y * 90, 44))
        buf = BytesIO()
        pic.save(buf, format="PNG")
        img = self.layer_pixels(
            lambda s: s.replace("<a:xfrm>", '<a:xfrm flipH="1" flipV="true">').replace(
                "<a:stretch>", '<a:srcRect l="25000" r="25000"/><a:stretch>'
            ),
            media=buf.getvalue(),
        )
        self.assertEqual(img.getpixel((0, 0)), (120, 90, 44))
        self.assertEqual(img.getpixel((71, 35)), (60, 0, 44))

    def test_layers_clip(self):
        img = self.layer_pixels(
            lambda s: s.replace('x="0"', 'x="-457200"').replace('y="0"', 'y="228600"')
        )
        self.assertEqual(img.getpixel((35, 18)), (12, 34, 56))
        for xy in [(36, 18), (35, 17)]:
            self.assertEqual(img.getpixel(xy), (255, 255, 255))

    def raster_fixture(self, mode="RGB", fmt="PNG", **options):
        from io import BytesIO

        from PIL import Image

        img = Image.new("RGB", (4, 2))
        for y in range(2):
            for x in range(4):
                img.putpixel((x, y), (x * 60, y * 90, 44))
        out = BytesIO()
        img.convert(mode).save(out, format=fmt, **options)
        return out.getvalue()

    def test_layers_quarter_turn(self):
        img = self.layer_pixels(
            lambda s: s.replace("<a:xfrm>", '<a:xfrm rot="5400000">'),
            media=self.raster_fixture(),
        )
        self.assertEqual(img.getpixel((17, 15)), (255, 255, 255))
        self.assertEqual(img.getpixel((18, 0)), (60, 90, 44))
        self.assertEqual(img.getpixel((53, 35)), (120, 0, 44))
        self.assertEqual(img.getpixel((54, 35)), (255, 255, 255))

    def test_layers_reverse_turn(self):
        img = self.layer_pixels(
            lambda s: s.replace("<a:xfrm>", '<a:xfrm rot="-5400000" flipV="1">'),
            media=self.raster_fixture(),
        )
        self.assertEqual(img.getpixel((18, 0)), (120, 90, 44))
        self.assertEqual(img.getpixel((53, 35)), (60, 0, 44))

    def test_layers_rotation_crop(self):
        img = self.layer_pixels(
            lambda s: s.replace(
                "<a:xfrm>", '<a:xfrm rot="32400000" flipH="true">'
            ).replace("<a:stretch>", '<a:srcRect l="25000" r="25000"/><a:stretch>'),
            media=self.raster_fixture(),
        )
        self.assertEqual(img.getpixel((0, 0)), (60, 90, 44))
        self.assertEqual(img.getpixel((71, 35)), (120, 0, 44))

    def test_layers_diagonal(self):
        img = self.layer_pixels(
            lambda s: s.replace("<a:xfrm>", '<a:xfrm rot="2700000">'), alpha=128
        )
        for y in range(36):
            for x in range(72):
                dx, dy = x - 35.5, y - 17.5
                inside = (dx + dy) ** 2 < 2 * 36**2 and (dy - dx) ** 2 < 2 * 18**2
                self.assertEqual(
                    img.getpixel((x, y)), (133, 144, 155) if inside else (255, 255, 255)
                )

    def test_layers_jpeg(self):
        img = self.layer_pixels(
            target="../media/page.JpEg",
            asset="page.JpEg",
            media=self.raster_fixture(
                fmt="JPEG", quality=100, subsampling=0, progressive=True
            ),
        )
        self.assertTrue(
            all(abs(a - b) <= 3 for a, b in zip(img.getpixel((71, 35)), (180, 90, 44)))
        )

    def test_native_jpeg_gray(self):
        from io import BytesIO

        from PIL import Image

        data = self.raster_fixture(mode="L", fmt="JPEG")
        self.native_slides(media=data, target="../media/page.jpg", asset="page.jpg")
        with ZipFile(self.root / "result.zip") as z:
            img = Image.open(BytesIO(z.read("page-001.png")))
            reference = (
                Image.open(BytesIO(data))
                .convert("RGB")
                .resize((72, 36), Image.Resampling.NEAREST)
            )
            self.assertEqual(img.tobytes(), reference.tobytes())

    def test_layers_invalid_jpeg(self):
        for data in [
            b"bad",
            self.raster_fixture(),
            self.raster_fixture(mode="CMYK", fmt="JPEG"),
        ]:
            with self.assertRaises(SystemExit):
                self.native_slides(
                    mode="layers",
                    media=data,
                    target="../media/page.jpg",
                    asset="page.jpg",
                )
            self.assertFalse((self.root / "result.zip").exists())

    def test_layers_rotation_limits(self):
        for angle in ["bad", "0.1", "2147483648", "-2147483649"]:
            with self.assertRaises(SystemExit):
                self.native_slides(
                    mode="layers",
                    edit=lambda s, a=angle: s.replace(
                        "<a:xfrm>", f'<a:xfrm rot="{a}">'
                    ),
                )
            self.assertFalse((self.root / "result.zip").exists())

    def test_layers_reject(self):
        for original, sub in [
            ("<a:xfrm>", '<a:xfrm rot="invalid">'),
            ("<a:stretch>", '<a:srcRect l="80000" r="20000"/><a:stretch>'),
            ("<a:stretch>", '<a:srcRect l="-1"/><a:stretch>'),
            ("<p:spTree>", "<p:spTree><p:sp/>"),
            ("<a:off ", '<a:off x="5" y="0"/><a:off '),
            ('cx="914400"', 'cx="0"'),
            ('r:embed="i"', 'r:link="i"'),
            ("<p:pic>", "<p:pic/>" * 257 + "<p:pic>"),
        ]:
            with self.subTest(sub=sub), self.assertRaises(SystemExit):
                self.native_slides(
                    mode="layers", edit=lambda s, a=original, b=sub: s.replace(a, b)
                )
            self.assertFalse((self.root / "result.zip").exists())

    def test_layers_external(self):
        with self.assertRaises(SystemExit):
            self.native_slides(mode="layers", target="https://example.invalid/x.png")
        self.assertFalse((self.root / "result.zip").exists())

    def test_slides_native(self):
        import struct

        self.native_slides()
        with ZipFile(self.root / "result.zip") as z:
            self.assertEqual(
                struct.unpack(">II", z.read("page-001.png")[16:24]), (72, 36)
            )
            self.assertTrue(z.read("slides.pdf").startswith(b"%PDF-"))
            self.assertIn(b"/Image", z.read("slides.pdf"))

    def test_slides_unsupported(self):
        for extra in ["<p:sp/>", "<a:srcRect/>", "<a:alphaModFix/>", "<p:pic/>"]:
            with (
                self.subTest(extra=extra),
                self.assertRaisesRegex(SystemExit, "full-slide"),
            ):
                self.native_slides(
                    edit=lambda s, x=extra: s.replace("</p:sld>", x + "</p:sld>")
                )
            self.assertFalse((self.root / "result.zip").exists())

    def test_slides_geometry(self):
        for token in ['x="12"', 'x="-1"']:
            with self.subTest(token=token), self.assertRaises(SystemExit):
                self.native_slides(edit=lambda s, t=token: s.replace('x="0"', t))
        with self.assertRaises(SystemExit):
            self.native_slides(alpha=127)

    def test_slides_relationships(self):
        for target in [
            "../media/../page.png",
            "https://example.invalid/page.png",
            "../media/missing.png",
        ]:
            with self.subTest(target=target), self.assertRaises(SystemExit):
                self.native_slides(target=target)
        with self.assertRaisesRegex(SystemExit, "Duplicate"):
            self.native_slides(duplicate=True)
        with self.assertRaisesRegex(SystemExit, "Macro"):
            self.native_slides(macro=True)
        self.assertFalse((self.root / "result.zip").exists())

    def test_agent(self):
        self.assertEqual(set(TRANSFER), set(CASES))
        plan = validate(
            [
                {"tool": k, "args": s.split()}
                for k, s in CASES.items()
                if k != "slides-export"
            ]
        )
        with patch.dict(os.environ, {"CURL_HOME": str(self.root)}):
            result = execute(plan, self.root, Event(), lambda *_: None)[1]
        self.assertEqual(result["status"], "completed", result)
        page = (self.root / "status.html").read_text()
        self.assertIn("A &lt; B &amp; C", page)
        self.assertEqual(page.count("P00512"), 2)
        self.assertIn('data-scope="部分"', page)
        self.assertIn('data-scope="未接入"', page)
        self.assertIn("已注册 1 项", page)
        for k in ("papers.zip", "video.zip"):
            with ZipFile(self.root / k) as z:
                self.assertEqual(z.namelist(), ["manifest.tsv"])
                self.assertEqual(z.read("manifest.tsv").count(b"planned"), 1)

    @unittest.skipIf(os.name == "nt", "POSIX fixtures")
    def test_external_contract(self):
        pdf = bytearray(b"%PDF-1.4\n")
        offsets = []
        for i, entry in enumerate(
            [
                "/Type /Catalog /Pages 2 0 R",
                "/Type /Pages /Kids [3 0 R] /Count 1",
                "/Type /Page /Parent 2 0 R /MediaBox [0 0 10 10]",
            ],
            1,
        ):
            offsets.append(len(pdf))
            pdf.extend(f"{i} 0 obj\n<< {entry} >>\nendobj\n".encode())
        xref = len(pdf)
        pdf.extend(b"xref\n0 4\n0000000000 65535 f \n")
        for n in offsets:
            pdf.extend(f"{n:010} 00000 n \n".encode())
        pdf.extend(
            f"trailer\n<< /Size 4 /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
        )
        (self.root / "sample.pdf").write_bytes(pdf)
        for program, script in {
            "curl": 'test "$1" = "-q" || exit 3\ncp "$(dirname "$0")/sample.pdf" paper-001.pdf',
            "yt-dlp": 'test "$1" = "--ignore-config" || exit 3\nprintf "0000ftypisom" > media.mp4',
            "ffprobe": """echo '{"streams":[{"codec_type":"video","height":360},{"codec_type":"audio"}]}'""",
            "soffice": 'printf "%%PDF-test" > slides.pdf',
            "pdftoppm": 'printf "image" > page-1.png',
        }.items():
            p = self.root / program
            p.write_text("#!/bin/sh\nset -eu\n" + script + "\n")
            p.chmod(0o700)
        with ZipFile(self.root / "slides.pptx", "w") as z:
            z.writestr("ppt/presentation.xml", "test")
        with patch.dict(
            os.environ, {"PATH": str(self.root) + os.pathsep + os.environ["PATH"]}
        ):
            for k, member in [
                ("slides-export", "page-1.png"),
                ("paper-fetch", "paper-001.pdf"),
                ("video-fetch", "media.mp4"),
            ]:
                with ZipFile(self.call(k, k != "slides-export")) as z:
                    self.assertIn(member, z.namelist())
                    self.assertIsNone(z.testzip())

    def test_normalized_paper_order(self):
        (self.root / "papers.txt").write_text(
            "https://arxiv.org/abs/1706.03762\narXiv:1706.03762\nhttps://arxiv.org/pdf/1706.03762.pdf\nhttps://doi.org/10.1371/journal.pone.0000308\n1406.2661v2\n"
        )
        with ZipFile(self.call("paper-fetch")) as z:
            lines = z.read("manifest.tsv").decode().splitlines()
            self.assertEqual(len(lines), 4)
            self.assertTrue(lines[1].startswith("https://arxiv.org/pdf/1706.03762\t"))
            self.assertIn(
                "journals.plos.org/plosone/article/file?id=10.1371/journal.pone.0000308&type=printable",
                lines[2],
            )
            self.assertIn("1406.2661v2", lines[3])

    def test_video_links(self):
        for url, canonical in [
            (
                "https://youtu.be/example0001?si=tracking",
                "https://www.youtube.com/watch?v=example0001",
            ),
            (
                "https://www.bilibili.com/video/BV1xx411c7mD/?p=2&share_source=example",
                "https://www.bilibili.com/video/BV1xx411c7mD?p=2",
            ),
        ]:
            (self.root / "video.txt").write_text(url)
            path = self.call("video-fetch")
            with ZipFile(path) as z:
                self.assertEqual(
                    z.read("manifest.tsv").decode().splitlines()[1].split("\t")[0],
                    canonical,
                )
            path.unlink()

    @unittest.skipIf(os.name == "nt", "POSIX fixtures")
    def test_invalid_payloads(self):
        for program, k, script in [
            ("curl", "paper-fetch", 'printf "%%PDF-truncated" > paper-001.pdf'),
            ("yt-dlp", "video-fetch", 'printf "not a media file" > media.mp4'),
        ]:
            exe = self.root / program
            exe.write_text("#!/bin/sh\n" + script + "\n")
            exe.chmod(0o700)
            with (
                patch.dict(
                    os.environ,
                    {"PATH": str(self.root) + os.pathsep + os.environ["PATH"]},
                ),
                self.assertRaises(SystemExit),
            ):
                self.call(k, True)
            self.assertFalse((self.root / CASES[k].split()[-1]).exists())

    def test_reject(self):
        for k, name, s in [
            ("paper-fetch", "papers.txt", "1713.03762\n"),
            ("paper-fetch", "papers.txt", "10.1371/journal.pone.0000308&extra=1"),
            ("paper-fetch", "papers.txt", "https://arxiv.org.invalid/abs/1706.03762"),
            (
                "video-fetch",
                "video.txt",
                "https://www.youtube.com/playlist?list=anything",
            ),
            (
                "video-fetch",
                "video.txt",
                "https://www.bilibili.com/video/BV1xx411c7mD?p=0",
            ),
            ("video-fetch", "video.txt", "https://youtube.com.invalid/a\n"),
            ("plugin-status", "inventory.tsv", "bad\n"),
        ]:
            (self.root / name).write_text(s)
            with self.assertRaises(SystemExit):
                self.call(k)
            self.assertFalse((self.root / CASES[k].split()[-1]).exists())
