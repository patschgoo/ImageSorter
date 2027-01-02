"""Made-up test photos and videos for a phone. Writes <out>/sdcard/... and <out>/manifest.json.
Usage: make_media.py <out> [--many N] [--big MB]"""
import argparse, json, os, random, shutil, struct, subprocess, time
from datetime import datetime, timedelta
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

ap = argparse.ArgumentParser(); ap.add_argument("out"); ap.add_argument("--many", type=int, default=0); ap.add_argument("--big", type=int, default=0)
a = ap.parse_args()
out = Path(a.out); sd = out / "sdcard"; sd.mkdir(parents=True, exist_ok=True)
CAM, SHOTS, WA, DL, OTHER = "DCIM/Camera", "Pictures/Screenshots", "Pictures/WhatsApp Images", "Download", "Pictures/Instagram"
now = datetime.now().replace(microsecond=0)
items = []
COL = [(200, 80, 40), (40, 120, 200), (40, 160, 90), (150, 60, 170), (190, 160, 40), (60, 60, 70)]
PLACES = {"lindau": (47.5460, 9.6840), "tokyo": (35.6762, 139.6503), "newyork": (40.7128, -74.0060), "sydney": (-33.8688, 151.2093)}

def dms(v):
    v = abs(v); d = int(v); m = int((v - d) * 60); s = round(((v - d) * 60 - m) * 60, 3)
    return (d, m, s)

def put(folder, name, when, draw=None, size=(1200, 900), gps=None, orient=None, fmt=None, noise=False, stamp=True):
    p = sd / folder / name; p.parent.mkdir(parents=True, exist_ok=True)
    n = len(items)
    img = Image.effect_noise(size, 90).convert("RGB") if noise else Image.new("RGB", size, COL[n % 6])
    d = ImageDraw.Draw(img)
    for i in range(0, size[0], 97): d.line([(i, 0), (size[0] - i, size[1])], fill=COL[(n + 1) % 6], width=5)
    d.text((40, 40), f"{n:03d}", fill="white", font=ImageFont.load_default(size=size[1] // 4))
    d.text((40, size[1] * 2 // 3), name[:26], fill="white", font=ImageFont.load_default(size=max(12, size[1] // 14)))
    ext = name.rsplit(".", 1)[-1].lower(); kw = {}
    if ext in ("jpg", "jpeg", "webp", "heic") and stamp:
        ex = Image.Exif(); ex[0x010F] = "TestCam"; ex[0x0110] = "Model T"
        if orient: ex[0x0112] = orient
        ifd = ex.get_ifd(0x8769); t = when.strftime("%Y:%m:%d %H:%M:%S"); ex[0x0132] = t; ifd[0x9003] = t; ifd[0x9004] = t
        if gps:
            g = ex.get_ifd(0x8825); g[1] = "N" if gps[0] >= 0 else "S"; g[2] = dms(gps[0]); g[3] = "E" if gps[1] >= 0 else "W"; g[4] = dms(gps[1])
        kw["exif"] = ex.tobytes()
    if ext in ("jpg", "jpeg"): kw["quality"] = 96 if noise else 85
    img.save(p, **kw)
    return done(p, folder, when, gps=gps)

def done(p, folder, when, gps=None, video=False):
    os.utime(p, (when.timestamp(),) * 2)
    items.append({"path": f"{folder}/{p.name}", "name": p.name, "folder": folder, "size": p.stat().st_size, "when": when.isoformat(), "gps": gps, "video": video})
    return p

def video(folder, name, when, secs=4, size="640x360", gps=None, pad=0, rate="400k"):
    p = sd / folder / name; p.parent.mkdir(parents=True, exist_ok=True)
    m = []
    if gps: m = ["-metadata", "location=%+08.4f%+09.4f/" % gps]
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc2=size={size}:rate=25", "-f", "lavfi", "-i", "sine=440", "-t", str(secs),
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-b:v", rate, "-minrate", rate, "-maxrate", rate, "-bufsize", "2M", "-c:a", "aac", "-metadata", "creation_time=" + when.astimezone().isoformat(), *m,
        "-movflags", "+faststart", str(p)], check=True)
    if gps: subprocess.run(["exiftool", "-q", "-overwrite_original", "-UserData:GPSCoordinates=%s, %s, 400" % gps, str(p)], check=True)   # as phones write it
    if pad:                       # a valid "free" box at the end makes the file large without a long encode
        rnd = random.Random(7)
        with open(p, "ab") as f:
            f.write(struct.pack(">I4sQ", 1, b"free", pad * 1048576 + 16))
            for _ in range(pad): f.write(rnd.randbytes(1048576))
    return done(p, folder, when, gps=gps, video=True)

P = list(PLACES.values())
days = [0, 0, 1, 1, 3, 10, 10, 20, 45, 46, 70, 130, 200, 280, 365, 400, 500, 700, 900, 1200]
for i, dd in enumerate(days):
    w = now - timedelta(days=dd, minutes=7 * i + 5)
    put(CAM, w.strftime("IMG_%Y%m%d_%H%M%S.jpg"), w, gps=P[i % 4] if i % 2 == 0 else None, size=(1600, 1200) if i % 3 else (1200, 1600))
put(CAM, "turned.jpg", now - timedelta(days=5), orient=6)
put(CAM, "panorama.jpg", now - timedelta(days=6), size=(6000, 900))
put(CAM, "Übung 100% #1 + test & more.jpg", now - timedelta(days=7))
put(CAM, "over8mb.jpg", now - timedelta(days=8), size=(4000, 3000), noise=True, gps=P[0])
try:
    import pillow_heif; pillow_heif.register_heif_opener()
    put(CAM, "iphone.heic", now - timedelta(days=9), gps=P[1])
except ImportError: pass
bad = sd / CAM / "broken.jpg"; bad.write_bytes(b"\xff\xd8\xff\xe0not really a photo" * 40); done(bad, CAM, now - timedelta(days=12))
video(CAM, "VID_lindau.mp4", now - timedelta(days=2), gps=P[0])
video(CAM, "VID_30mb.mp4", now - timedelta(days=4), secs=20, size="1280x720", rate="12M")
for i, dd in enumerate([1, 30, 100, 150, 400]):
    w = now - timedelta(days=dd); put(SHOTS, w.strftime("Screenshot_%Y%m%d-%H%M%S.png"), w, size=(720, 1440))
for i in range(4): put(WA, f"IMG-2026{i+1:02d}01-WA000{i}.jpg", now - timedelta(days=15 * i + 2), size=(900, 900), stamp=False)
put(DL, "picture.webp", now - timedelta(days=25)); put(DL, "anim.gif", now - timedelta(days=26), size=(300, 300))
src = [i for i in items if i["folder"] == CAM][:2]
for s in src:                     # exact copies
    c = sd / DL / ("copy of " + s["name"]); shutil.copyfile(sd / s["path"], c); done(c, DL, datetime.fromisoformat(s["when"]), gps=s["gps"])
put(OTHER, "insta.jpg", now - timedelta(days=33))
if a.big: video(CAM, "VID_big.mp4", now - timedelta(days=11), pad=a.big)
for i in range(a.many):
    w = now - timedelta(hours=9 * i); p = sd / CAM / f"many_{i:05d}.jpg"
    img = Image.new("RGB", (320, 240), (i % 256, i // 7 % 256, 90)); ImageDraw.Draw(img).text((90, 80), str(i), fill="white", font=ImageFont.load_default(size=60))
    ex = Image.Exif(); ex.get_ifd(0x8769)[0x9003] = w.strftime("%Y:%m:%d %H:%M:%S"); img.save(p, exif=ex.tobytes(), quality=70); done(p, CAM, w)
(out / "manifest.json").write_text(json.dumps(items, indent=1))
print(len(items), "files,", sum(i["size"] for i in items) // 1048576, "MB")
