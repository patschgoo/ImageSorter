"""Bake src/imagesorter/ui/terrain.jpg, the land on the globe: natural land colours (NASA Blue Marble) made
lighter and calmer, with shaded relief worked out from elevation (Terrain Tiles, AWS Open Data). The sea is
drawn by the globe itself, so sea pixels take the colour of the nearest land. Needs numpy, Pillow, scipy.

    python packaging/make_terrain.py marble.jpg tiles/ world src/imagesorter/ui/terrain.jpg 8192
    python packaging/make_terrain.py marble.jpg tiles/ inset OUT.jpg Z X0 X1 Y0 Y1      one area, from zoom-Z tiles

Then the lighter copy for phones (ui/terrain-small.jpg, 4096 x 2048), made from the full one:

    python -c "from PIL import Image as I; I.MAX_IMAGE_PIXELS=None; I.open('src/imagesorter/ui/terrain.jpg').resize((4096, 2048), I.LANCZOS).save('src/imagesorter/ui/terrain-small.jpg', quality=84, optimize=True, progressive=True)"

marble.jpg: Blue Marble Next Generation, 4096 x 2048 or larger, equirectangular (NASA, public domain).
tiles/: the 1,024 zoom-5 "terrarium" PNGs as <z>_<x>_<y>.png, from
https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png (https://registry.opendata.aws/terrain-tiles/).
"""
import sys
import numpy as np
from PIL import Image
from scipy import ndimage

Image.MAX_IMAGE_PIXELS = None
marble, tiles, mode, out = sys.argv[1:5]


def mosaic(z, x0, x1, y0, y1):
    m = np.zeros(((y1 - y0 + 1) * 256, (x1 - x0 + 1) * 256), np.float32)
    for x in range(x0, x1 + 1):
        for y in range(y0, y1 + 1):
            t = np.asarray(Image.open(f"{tiles}/{z}_{x}_{y}.png").convert("RGB"), dtype=np.float32)
            m[(y - y0) * 256:(y - y0 + 1) * 256, (x - x0) * 256:(x - x0 + 1) * 256] = t[..., 0] * 256 + t[..., 1] + t[..., 2] / 256 - 32768
    return m


def merc_row(lat, n):
    return (1 - np.arcsinh(np.tan(np.radians(lat))) / np.pi) / 2 * n


def bake(elev, lats, lon_step_deg, colour, strength):
    """elev in metres on a lat/lon grid; colour the same size, 0..1."""
    sea = elev <= 0
    idx = ndimage.distance_transform_edt(sea, return_distances=False, return_indices=True)
    col = colour[idx[0], idx[1]]
    del idx
    col = np.clip(col, 0, 1) ** 0.62
    grey = col.mean(axis=2, keepdims=True)
    col = grey + (col - grey) * 0.78
    col = col * 0.86 + np.array([0.93, 0.91, 0.84], np.float32) * 0.14
    land = np.maximum(elev, 0)
    metres_y = 111320.0 * abs(lats[0] - lats[1])
    metres_x = 111320.0 * lon_step_deg * np.maximum(np.cos(np.radians(lats)), 0.15)
    dy, dx = np.gradient(land)
    slope = -(dx / metres_x[:, None]) - (dy / metres_y)           # lit from the north-west
    shade = np.clip(np.tanh(slope * strength) * 0.34, -0.34, 0.26)
    col = np.clip(col * (1 + shade)[..., None], 0, 1)
    return (col * 255).astype(np.uint8)


if mode == "world":
    width = int(sys.argv[5]); height = width // 2
    src = mosaic(5, 0, 31, 0, 31)                                  # 8192 x 8192, Mercator
    if width < 8192:
        src = ndimage.gaussian_filter(src, 8192 / width * 0.5)
    lats = 90 - (np.arange(height) + 0.5) * 180 / height
    rows = np.clip(merc_row(np.clip(lats, -85.0, 85.0), 8192), 0, 8191)
    cols = (np.arange(width) + 0.5) * 8192 / width
    elev = ndimage.map_coordinates(src, np.meshgrid(rows, cols, indexing="ij"), order=1, mode="nearest").astype(np.float32)
    del src
    elev[lats < -85.0] = np.maximum(elev[lats < -85.0], 2500)     # the middle of Antarctica is land
    colour = np.asarray(Image.open(marble).convert("RGB").resize((width, height), Image.BICUBIC), dtype=np.float32) / 255
    img = bake(elev, lats, 360 / width, colour, 9.0)
    Image.fromarray(img).save(out, quality=84, optimize=True, progressive=True)
    print(out, img.shape)
else:
    z, x0, x1, y0, y1 = map(int, sys.argv[5:10])
    n = 2 ** z
    src = mosaic(z, x0, x1, y0, y1)
    west, east = x0 / n * 360 - 180, (x1 + 1) / n * 360 - 180
    lat_of = lambda y: np.degrees(np.arctan(np.sinh(np.pi * (1 - 2 * y / n))))
    north, south = float(lat_of(y0)), float(lat_of(y1 + 1))
    width = src.shape[1]
    height = int(round(width * (north - south) / (east - west)))
    lats = north - (np.arange(height) + 0.5) * (north - south) / height
    rows = np.clip(merc_row(lats, n * 256) - y0 * 256, 0, src.shape[0] - 1)
    elev = ndimage.map_coordinates(src, np.meshgrid(rows, np.arange(width) + 0.5, indexing="ij"), order=1, mode="nearest").astype(np.float32)
    big = Image.open(marble).convert("RGB")
    W, H = big.size
    box = ((west + 180) / 360 * W, (90 - north) / 180 * H, (east + 180) / 360 * W, (90 - south) / 180 * H)
    colour = np.asarray(big.resize((width, height), Image.BICUBIC, box=box), dtype=np.float32) / 255
    # The colour picture is coarse here: where it shows sea but the ground is land, take the land's colour.
    blue = (colour[..., 2] > np.maximum(colour[..., 0], colour[..., 1]) * 0.97) & (elev > 0)
    idx = ndimage.distance_transform_edt(blue, return_distances=False, return_indices=True)
    colour = colour[idx[0], idx[1]]
    img = bake(elev, lats, (east - west) / width, colour, 5.0)
    Image.fromarray(img).save(out, quality=86, optimize=True, progressive=True)
    print(out, img.shape, "bounds west south east north:", west, south, east, north)
