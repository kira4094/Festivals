"""Export one white-background entry line-art PNG."""

import argparse
from pathlib import Path

from PIL import Image, ImageChops


CANVAS_SIZE = (2048, 2048)
SAFE_START = 512
SAFE_END = 1536
SAFE_SIZE = SAFE_END - SAFE_START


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


def fit_to_canvas(master):
    ink = ImageChops.invert(master)
    bounds = ink.getbbox()
    if bounds is None:
        raise ValueError("母稿中没有可见线条")
    if master.size == CANVAS_SIZE and in_safe_area(bounds):
        return master

    ink = ink.crop(bounds)
    if max(ink.size) > SAFE_SIZE:
        scale = SAFE_SIZE / max(ink.size)
        size = tuple(max(1, round(side * scale)) for side in ink.size)
        ink = ink.resize(size, Image.Resampling.LANCZOS)
        if ink.getbbox() is None:
            raise ValueError("缩小后没有可见笔画。请调整母稿的线宽或构图。")

    position = tuple((canvas - side) // 2 for canvas, side in zip(CANVAS_SIZE, ink.size))
    canvas = Image.new("L", CANVAS_SIZE, 255)
    canvas.paste(ImageChops.invert(ink), position)
    return canvas


def verify(path, expected):
    with Image.open(path) as image:
        if (image.format, image.mode, image.size) != ("PNG", "L", CANVAS_SIZE):
            raise ValueError("all.png 的 PNG 格式或尺寸异常")
        bounds = ImageChops.invert(image).getbbox()
        if bounds is None or not in_safe_area(bounds):
            raise ValueError(f"all.png 缺少可见笔画或超出安全区：{bounds}")
        if ImageChops.difference(image, expected).getbbox():
            raise ValueError("all.png 的保存结果与预期像素不同")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("master", type=Path)
    parser.add_argument("output", type=Path, help="尚未存在的输出目录")
    args = parser.parse_args()

    try:
        image = fit_to_canvas(load_grayscale(args.master))
        args.output.mkdir()
        path = args.output / "all.png"
        created = False
        try:
            with path.open("xb") as stream:
                created = True
                image.save(stream, format="PNG")
            verify(path, image)
        except (OSError, ValueError):
            if created:
                path.unlink()
            args.output.rmdir()
            raise
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")

    print(f"已导出并核验尺寸和安全区：{path}")


if __name__ == "__main__":
    main()
