"""Split a locked line-art raster into three aligned, white-background PNGs."""

import argparse
from pathlib import Path

from PIL import Image, ImageChops


CANVAS_SIZE = (2048, 2048)
SAFE_START = 512
SAFE_END = 1536
SAFE_SIZE = SAFE_END - SAFE_START
NAMES = ("all.png", "motion.png", "static.png")


def load_grayscale(path):
    with path.open("rb") as stream, Image.open(stream) as source:
        high_depth = source.mode.startswith("I;16") or source.mode in ("I", "F")
        if source.format == "PNG":
            # Pillow opens 16-bit color PNGs as RGB/RGBA, so check the IHDR bit depth.
            position = stream.tell()
            stream.seek(24)
            bit_depth = stream.read(1)
            stream.seek(position)
            high_depth = high_depth or bit_depth == b"\x10"
        if high_depth:
            raise ValueError(f"请先将高位深图像转换为 1 位或 8 位图像：{path}")
        red, green, blue, alpha = source.convert("RGBA").split()
    if (alpha.getextrema() != (255, 255)
            or ImageChops.difference(red, green).getbbox()
            or ImageChops.difference(red, blue).getbbox()):
        raise ValueError(f"需要不透明的中性灰度图像：{path}")
    return red


def in_safe_area(bounds):
    return min(bounds[:2]) >= SAFE_START and max(bounds[2:]) <= SAFE_END


def make_layers(master, motion_mask, *, mixed):
    ink = ImageChops.invert(master)
    bounds = ink.getbbox()
    if bounds is None:
        raise ValueError("母稿中没有可见线条")
    ink = ink.crop(bounds)
    motion_mask = motion_mask.crop(bounds)
    if mixed:
        motion_ink = ImageChops.multiply(ink, motion_mask)
        static_ink = ImageChops.subtract(ink, motion_ink)
        if motion_ink.getbbox() is None:
            raise ValueError("归属掩膜的动效组没有可见笔画。全静时使用 --no-motion。")
        if static_ink.getbbox() is None:
            raise ValueError("归属掩膜的静态组没有可见笔画。全动时使用 --all-motion。")

    if max(ink.size) > SAFE_SIZE:
        scale = SAFE_SIZE / max(ink.size)
        size = tuple(max(1, round(side * scale)) for side in ink.size)
        ink = ink.resize(size, Image.Resampling.LANCZOS)
        if ink.getbbox() is None:
            raise ValueError("缩小后全元素图没有可见笔画。请调整母稿的线宽或构图。")
        # At a resampled boundary, assign each pixel to the stronger ink contribution.
        if mixed:
            motion_ink = motion_ink.resize(size, Image.Resampling.LANCZOS)
            static_ink = static_ink.resize(size, Image.Resampling.LANCZOS)
            motion_mask = ImageChops.subtract(motion_ink, static_ink).point([0] + [255] * 255)
        else:
            motion_mask = Image.new("L", size, motion_mask.getpixel((0, 0)))

    if master.size == CANVAS_SIZE and in_safe_area(bounds):
        position = bounds[:2]
    else:
        position = tuple((canvas - side) // 2 for canvas, side in zip(CANVAS_SIZE, ink.size))
    cropped_master = ImageChops.invert(ink)
    white = Image.new("L", ink.size, 255)
    motion = Image.composite(cropped_master, white, motion_mask)
    static = Image.composite(white, cropped_master, motion_mask)
    if mixed:
        for name, layer in (("动效组", motion), ("静态组", static)):
            if layer.getextrema() == (255, 255):
                raise ValueError(f"缩小后{name}没有可见笔画。请调整母稿的线宽或构图。")
    outputs = []
    for layer in (cropped_master, motion, static):
        canvas = Image.new("L", CANVAS_SIZE, 255)
        canvas.paste(layer, position)
        outputs.append(canvas)
    return outputs


def verify(output, expected_layers):
    reopened = []
    for name, expected in zip(NAMES, expected_layers):
        with Image.open(output / name) as image:
            if (image.format, image.mode, image.size) != ("PNG", "L", CANVAS_SIZE):
                raise ValueError(f"{name} 的 PNG 格式或尺寸异常")
            bounds = ImageChops.invert(image).getbbox()
            if bounds and not in_safe_area(bounds):
                raise ValueError(f"{name} 的可见像素超出安全区：{bounds}")
            if ImageChops.difference(image, expected).getbbox():
                raise ValueError(f"{name} 的保存结果与预期像素不同")
            reopened.append(image.copy())

    master, motion, static = reopened
    if ImageChops.difference(ImageChops.darker(motion, static), master).getbbox():
        raise ValueError("分图无法逐像素复合为全元素图")
    if ImageChops.invert(ImageChops.lighter(motion, static)).getbbox():
        raise ValueError("分图存在归属重叠的可见像素")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("master", type=Path)
    parser.add_argument("output", type=Path, help="尚未存在的输出目录")
    choices = parser.add_mutually_exclusive_group(required=True)
    choices.add_argument("--motion-mask", type=Path, help="白色表示动效归属")
    choices.add_argument("--all-motion", action="store_true")
    choices.add_argument("--no-motion", action="store_true")
    args = parser.parse_args()

    try:
        master = load_grayscale(args.master)
        if args.motion_mask:
            mask = load_grayscale(args.motion_mask)
            if mask.size != master.size or any(mask.histogram()[1:255]):
                raise ValueError("归属掩膜必须与母稿同尺寸且只含纯黑与纯白")
        else:
            mask = Image.new("L", master.size, 255 if args.all_motion else 0)
        layers = make_layers(master, mask, mixed=args.motion_mask is not None)
        args.output.mkdir()
        created = []
        try:
            for name, layer in zip(NAMES, layers):
                path = args.output / name
                with path.open("xb") as stream:
                    created.append(path)
                    layer.save(stream, format="PNG")
            verify(args.output, layers)
        except (OSError, ValueError):
            for path in created:
                path.unlink()
            args.output.rmdir()
            raise
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")

    print(f"三张 PNG 已通过尺寸、安全区和逐像素复合检查：{args.output}")


if __name__ == "__main__":
    main()
