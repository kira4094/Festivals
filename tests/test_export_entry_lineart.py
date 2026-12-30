import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw


SCRIPT = (Path(__file__).resolve().parents[1]
          / "skills/festivals-prompts/scripts/export_entry_lineart.py")


class EntryLineartTest(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        self.master = self.root / "master.png"
        self.output = self.root / "export"

    def export(self):
        return subprocess.run(
            [sys.executable, "-X", "utf8", SCRIPT, self.master, self.output],
            capture_output=True, text=True, encoding="utf-8",
        )

    def load_output(self):
        self.assertEqual([path.name for path in self.output.iterdir()], ["all.png"])
        with Image.open(self.output / "all.png") as image:
            self.assertEqual((image.format, image.mode, image.size), ("PNG", "L", (2048, 2048)))
            return image.copy()

    def test_compliant_off_center_master_keeps_pixels_at_safety_edges(self):
        master = Image.new("L", (2048, 2048), 255)
        master.putpixel((512, 1535), 0)
        master.putpixel((516, 1530), 165)
        master.save(self.master)

        result = self.export()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIsNone(ImageChops.difference(self.load_output(), master).getbbox())

    def test_small_master_centers_without_upscaling(self):
        master = Image.new("L", (80, 60), 255)
        draw = ImageDraw.Draw(master)
        draw.line((15, 20, 24, 20), fill=0)
        draw.line((15, 21, 24, 21), fill=165)
        master.save(self.master)

        result = self.export()
        self.assertEqual(result.returncode, 0, result.stderr)
        image = self.load_output()
        self.assertEqual(ImageChops.invert(image).getbbox(), (1019, 1023, 1029, 1025))
        self.assertEqual(image.getpixel((1024, 1024)), 165)

    def test_oversized_master_scales_proportionally_within_safety_area(self):
        master = Image.new("RGBA", (1600, 1000), "white")
        ImageDraw.Draw(master).rectangle((50, 130, 1449, 829), fill="black")
        master.save(self.master)

        result = self.export()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(ImageChops.invert(self.load_output()).getbbox(), (512, 768, 1536, 1280))

    def test_existing_output_is_not_overwritten(self):
        Image.new("L", (10, 10), 0).save(self.master)
        self.output.mkdir()
        existing = self.output / "all.png"
        existing.write_bytes(b"existing")

        self.assertNotEqual(self.export().returncode, 0)
        self.assertEqual(existing.read_bytes(), b"existing")
        self.assertEqual(list(self.output.iterdir()), [existing])

    def test_invalid_master_is_rejected_without_creating_output(self):
        faint = Image.new("L", (4096, 3), 255)
        faint.putpixel((0, 0), 254)
        faint.putpixel((4095, 2), 254)
        for master, problem in (
            (Image.new("L", (2, 2), 255), "没有可见线条"),
            (faint, "缩小后没有可见笔画"),
            (Image.new("RGB", (2, 2), "red"), "不透明的中性灰度"),
            (Image.new("RGBA", (2, 2), (0, 0, 0, 127)), "不透明的中性灰度"),
            (Image.new("I;16", (2, 2), 32768), "高位深"),
        ):
            with self.subTest(problem=problem):
                master.save(self.master)
                result = self.export()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(problem, result.stderr)
                self.assertFalse(self.output.exists())


if __name__ == "__main__":
    unittest.main()
