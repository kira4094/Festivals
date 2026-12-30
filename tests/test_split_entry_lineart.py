import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw


SCRIPT = (Path(__file__).resolve().parents[1]
          / "skills/festivals-prompts/scripts/split_entry_lineart.py")
NAMES = ("all.png", "motion.png", "static.png")


class EntryLineartTest(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        self.master = self.root / "master.png"
        self.mask = self.root / "mask.png"
        self.output = self.root / "layers"

    def split(self, *options):
        return subprocess.run(
            [sys.executable, "-X", "utf8", SCRIPT, self.master, self.output, *options],
            capture_output=True, text=True, encoding="utf-8",
        )

    def load(self, name):
        with Image.open(self.output / name) as image:
            self.assertEqual((image.format, image.mode, image.size), ("PNG", "L", (2048, 2048)))
            return image.copy()

    def test_native_scale_preserves_ink_and_assigns_local_strokes(self):
        master = Image.new("L", (80, 60), 255)
        draw = ImageDraw.Draw(master)
        draw.line((15, 20, 24, 20), fill=0, width=1)
        draw.line((15, 21, 24, 21), fill=165, width=1)
        master.save(self.master)
        mask = Image.new("1", master.size)
        ImageDraw.Draw(mask).rectangle((20, 20, 24, 21), fill=1)
        mask.save(self.mask)

        result = self.split("--motion-mask", self.mask)
        self.assertEqual(result.returncode, 0, result.stderr)
        master, motion, static = [self.load(name) for name in NAMES]
        self.assertEqual(ImageChops.invert(master).getbbox(), (1019, 1023, 1029, 1025))
        self.assertEqual((master.getpixel((1023, 1024)), motion.getpixel((1023, 1024)),
                          static.getpixel((1023, 1024))), (165, 255, 165))
        self.assertEqual((master.getpixel((1024, 1024)), motion.getpixel((1024, 1024)),
                          static.getpixel((1024, 1024))), (165, 165, 255))
        self.assertIsNone(ImageChops.difference(ImageChops.darker(motion, static), master).getbbox())

    def test_oversized_master_fits_with_shared_aspect_and_exact_composite(self):
        master = Image.new("RGBA", (1600, 1000), "white")
        ImageDraw.Draw(master).rectangle((50, 130, 1449, 829), fill="black")
        master.save(self.master)
        mask = Image.new("1", master.size)
        ImageDraw.Draw(mask).rectangle((750, 0, 1599, 999), fill=1)
        mask.save(self.mask)

        result = self.split("--motion-mask", self.mask)
        self.assertEqual(result.returncode, 0, result.stderr)
        master, motion, static = [self.load(name) for name in NAMES]
        self.assertEqual(ImageChops.invert(master).getbbox(), (512, 768, 1536, 1280))
        self.assertEqual(ImageChops.invert(motion).getbbox(), (1024, 768, 1536, 1280))
        self.assertEqual(ImageChops.invert(static).getbbox(), (512, 768, 1024, 1280))
        self.assertIsNone(ImageChops.difference(ImageChops.darker(motion, static), master).getbbox())
        self.assertIsNone(ImageChops.invert(ImageChops.lighter(motion, static)).getbbox())

    def test_compliant_off_center_master_keeps_original_coordinates(self):
        master = Image.new("L", (2048, 2048), 255)
        master.putpixel((513, 515), 0)
        master.putpixel((516, 519), 165)
        master.save(self.master)
        mask = Image.new("1", master.size)
        mask.putpixel((513, 515), 1)
        mask.save(self.mask)

        result = self.split("--motion-mask", self.mask)
        self.assertEqual(result.returncode, 0, result.stderr)
        total, motion, static = [self.load(name) for name in NAMES]
        self.assertIsNone(ImageChops.difference(total, master).getbbox())
        self.assertEqual(ImageChops.invert(motion).getbbox(), (513, 515, 514, 516))
        self.assertEqual(ImageChops.invert(static).getbbox(), (516, 519, 517, 520))

    def test_mixed_mask_requires_visible_strokes_on_both_sides(self):
        master = Image.new("L", (10, 10), 255)
        master.putpixel((0, 0), 0)
        master.save(self.master)
        for point, flag in (((9, 9), "--no-motion"), ((0, 0), "--all-motion")):
            with self.subTest(flag=flag):
                mask = Image.new("1", master.size)
                mask.putpixel(point, 1)
                mask.save(self.mask)
                result = self.split("--motion-mask", self.mask)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(flag, result.stderr)
                self.assertFalse(self.output.exists())

    def test_shrinking_cannot_erase_a_whole_group_or_all_ink(self):
        master = Image.new("L", (4096, 3), 255)
        draw = ImageDraw.Draw(master)
        draw.line((0, 0, 4095, 0), fill=0)
        draw.line((0, 2, 4095, 2), fill=0)
        master.save(self.master)
        mask = Image.new("1", master.size)
        ImageDraw.Draw(mask).line((0, 0, 4095, 0), fill=1)
        mask.save(self.mask)

        result = self.split("--motion-mask", self.mask)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("缩小后动效组", result.stderr)
        self.assertFalse(self.output.exists())

        master = Image.new("L", master.size, 255)
        master.putpixel((0, 0), 254)
        master.putpixel((4095, 2), 254)
        master.save(self.master)
        for options in (("--motion-mask", self.mask), ("--all-motion",), ("--no-motion",)):
            with self.subTest(options=options):
                result = self.split(*options)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("缩小后全元素图", result.stderr)
                self.assertFalse(self.output.exists())

    def test_all_motion_and_no_motion_still_emit_three_images(self):
        Image.new("L", (1200, 200), 0).save(self.master)
        for flag, active, empty in (("--all-motion", "motion.png", "static.png"),
                                    ("--no-motion", "static.png", "motion.png")):
            with self.subTest(flag=flag):
                self.output = self.root / flag
                result = self.split(flag)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.load(empty).getextrema(), (255, 255))
                self.assertIsNone(ImageChops.difference(self.load(active), self.load("all.png")).getbbox())

    def test_invalid_inputs_and_existing_output_do_not_write(self):
        Image.new("L", (10, 10), 0).save(self.master)
        for mask in (Image.new("L", (9, 10), 255), Image.new("L", (10, 10), 128)):
            mask.save(self.mask)
            self.assertNotEqual(self.split("--motion-mask", self.mask).returncode, 0)
            self.assertFalse(self.output.exists())

        self.output.mkdir()
        existing = self.output / "all.png"
        existing.write_bytes(b"existing")
        self.assertNotEqual(self.split("--all-motion").returncode, 0)
        self.assertEqual(existing.read_bytes(), b"existing")
        self.assertEqual(list(self.output.iterdir()), [existing])

    def test_rejects_high_depth_master_and_mask_before_conversion(self):
        high_depth = Image.new("I;16", (4, 1))
        high_depth.putdata([65535, 0, 32768, 49152])
        high_depth.save(self.master)
        result = self.split("--all-motion")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("高位深", result.stderr)
        self.assertFalse(self.output.exists())

        Image.new("L", high_depth.size, 0).save(self.master)
        high_depth.save(self.mask)
        result = self.split("--motion-mask", self.mask)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("高位深", result.stderr)
        self.assertFalse(self.output.exists())


if __name__ == "__main__":
    unittest.main()
