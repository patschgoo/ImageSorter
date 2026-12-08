"""Draw the app icon as a Windows .ico and as the PNGs the app uses.

The picture is a grid of grey tiles with one amber photo lifted out of the middle, the same as
src/imagesorter/ui/icon.svg and the Android launcher icon. Small sizes get their own simpler
drawings, because the full picture turns to mush below 48 pixels.
"""
from pathlib import Path

from PIL import Image, ImageDraw

TOP, BOTTOM, RIM = (42, 47, 57), (20, 23, 28), (89, 97, 111)
TILE, GAP, AMBER, INK = (91, 99, 114), (28, 32, 39), (245, 165, 36), (26, 18, 6)
SMALL_TILE, SMALL_DOT = (42, 47, 56), (125, 134, 150)
SS = 4  # drawn this many times larger, then scaled down, for smooth edges
HERE = Path(__file__).parent


def _photo(size: int, to_px, lift: float, turn: float) -> Image.Image:
    """The amber photo with its dark surround, hills and sun, on a clear layer.

    It is drawn in the 108-unit space of the Android icon (centre 54, 54); `to_px` maps a unit to
    a pixel, `lift` enlarges it around the centre and `turn` rotates it (degrees, anticlockwise).
    """
    layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)

    def p(x, y):
        return to_px(54 + (x - 54) * lift), to_px(54 + (y - 54) * lift)

    k = abs(to_px(1) - to_px(0)) * lift
    d.rounded_rectangle([p(39, 39), p(69, 69)], radius=8 * k, fill=GAP)
    d.rounded_rectangle([p(42, 42), p(66, 66)], radius=6 * k, fill=AMBER)
    d.polygon([p(45, 62), p(51, 54), p(55, 58.5), p(58, 55.5), p(63, 62)], fill=INK)
    d.ellipse([p(57.5 - 2.6, 48 - 2.6), p(57.5 + 2.6, 48 + 2.6)], fill=INK)
    return layer.rotate(turn, resample=Image.Resampling.BICUBIC) if turn else layer


def art(size: int, window: float = 72) -> Image.Image:
    """The full picture on a square with no rounded corners; `window` is how many of the 108
    units are in view (72 is what an Android launcher shows; more leaves a wider margin)."""
    s = size * SS
    img = Image.new("RGBA", (s, s))
    d = ImageDraw.Draw(img)
    for y in range(s):
        t = y / (s - 1)
        d.line([(0, y), (s, y)], fill=tuple(round(a + (b - a) * t) for a, b in zip(TOP, BOTTOM)) + (255,))

    def to_px(u):
        return (u - (54 - window / 2)) * s / window

    k = s / window
    for cy in (31, 48, 65):
        for cx in (31, 48, 65):
            if (cx, cy) != (48, 48):
                d.rounded_rectangle([to_px(cx), to_px(cy), to_px(cx + 12), to_px(cy + 12)], radius=3 * k, fill=TILE)
    img.alpha_composite(_photo(s, to_px, 1.2, 8))
    return img.resize((size, size), Image.Resampling.LANCZOS)


def tile(size: int) -> Image.Image:
    """The picture on a rounded tile with a rim, as Windows shows it at 48 pixels and up."""
    s = size * SS
    inset, radius = s / 16, s * 52 / 256
    inner = round(s - 2 * inset)
    mask = Image.new("L", (s, s), 0)
    ImageDraw.Draw(mask).rounded_rectangle([inset, inset, s - inset, s - inset], radius=radius, fill=255)
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    img.paste(art(inner).resize((inner, inner)), (round(inset), round(inset)))
    img.putalpha(mask)
    ImageDraw.Draw(img).rounded_rectangle([inset, inset, s - inset, s - inset], radius=radius, outline=RIM + (255,), width=max(1, round(s * 3 / 256)))
    img.putalpha(mask)
    return img.resize((size, size), Image.Resampling.LANCZOS)


def small(size: int) -> Image.Image:
    """For 20 to 40 pixels: drawn on a 32-pixel grid, with smaller tiles and a bigger photo."""
    s = 32 * 8
    k = s / 32
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, s - 1, s - 1], radius=6 * k, fill=SMALL_TILE, outline=RIM, width=round(k))
    for cy in (3, 13.5, 24):
        for cx in (3, 13.5, 24):
            if (cx, cy) != (13.5, 13.5):
                d.rounded_rectangle([cx * k, cy * k, (cx + 5) * k, (cy + 5) * k], radius=1.2 * k, fill=SMALL_DOT)
    # The photo is 16 of the 32 pixels: the 24-unit photo of the big picture, two thirds as large.
    img.alpha_composite(_photo(s, lambda u: (16 + (u - 54) * 2 / 3) * k, 1.0, 8))
    return img.resize((size, size), Image.Resampling.LANCZOS)


def tiny() -> Image.Image:
    """16 pixels: every part sits on a whole pixel; the photo is not turned."""
    k = 8
    img = Image.new("RGBA", (16 * k, 16 * k), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    def box(x, y, w, h, fill, r=0):
        d.rounded_rectangle([x * k, y * k, (x + w) * k - 1, (y + h) * k - 1], radius=r * k, fill=fill)

    box(0, 0, 16, 16, SMALL_TILE, 3)
    for x, y in ((1, 1), (7, 1), (13, 1), (1, 7), (13, 7), (1, 13), (7, 13), (13, 13)):
        box(x, y, 2, 2, SMALL_DOT)
    box(3, 3, 10, 10, SMALL_TILE, 2)
    box(4, 4, 8, 8, AMBER, 1)
    d.polygon([(5 * k, 11 * k), (5 * k, 10 * k), (7 * k, 8 * k), (8 * k, 9 * k), (9 * k, 8 * k), (11 * k, 10 * k), (11 * k, 11 * k)], fill=INK)
    box(9, 5, 1, 1, INK)
    return img.resize((16, 16), Image.Resampling.BOX)


def main() -> None:
    sizes = {16: tiny(), **{n: small(n) for n in (20, 24, 32, 40)}, **{n: tile(n) for n in (48, 64, 128, 256)}}
    out = HERE / "ImageSorter.ico"
    sizes[256].save(out, sizes=[(n, n) for n in sizes], append_images=[im for n, im in sizes.items() if n != 256])
    sizes[256].save(HERE / "icon-256.png")
    ui = HERE.parent / "src" / "imagesorter" / "ui"
    tile(192).save(ui / "icon-192.png")
    # The phone's home screen may cut this one to a circle, so it has no corners and a wider margin.
    art(512, window=84).convert("RGB").save(ui / "icon-512.png")
    print("wrote", out)


if __name__ == "__main__":
    main()
