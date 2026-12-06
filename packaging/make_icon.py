"""Draw the app icon (same design as src/imagesorter/ui/icon.svg) as a Windows .ico."""
from pathlib import Path

from PIL import Image, ImageDraw

S = 1024
img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
k = S / 64
d.rounded_rectangle([2 * k, 2 * k, 62 * k, 62 * k], radius=14 * k, fill=(245, 165, 36, 255))
ink = (26, 18, 6, 255)
w = int(4.5 * k)
d.rounded_rectangle([13 * k, 17 * k, 51 * k, 47 * k], radius=5 * k, outline=ink, width=w)
d.ellipse([20 * k, 23 * k, 28 * k, 31 * k], fill=ink)
d.line([(15 * k, 44 * k), (28 * k, 32 * k), (36 * k, 39 * k), (42 * k, 34 * k), (50 * k, 42 * k)], fill=ink, width=w, joint="curve")
out = Path(__file__).with_name("ImageSorter.ico")
img.save(out, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
img.resize((256, 256), Image.Resampling.LANCZOS).save(Path(__file__).with_name("icon-256.png"))
print("wrote", out)
