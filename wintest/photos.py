"""Made-up test photos and videos (drawn by this script), like a phone backup folder."""
import io, os, random, subprocess, hashlib
from datetime import datetime, timedelta
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont, ImageFilter
def lp(p): return "\\\\?\\" + os.path.abspath(str(p))
def scene(seed, w=1000, h=750, shift=0, blur=0):
    r = random.Random(seed); c = lambda lo=30, hi=225: tuple(r.randint(lo, hi) for _ in range(3))
    top, bot = c(), c(); im = Image.new("RGB", (1, h)); im.putdata([tuple(int(a + (b - a) * y / h) for a, b in zip(top, bot)) for y in range(h)])
    im = im.resize((w, h)); d = ImageDraw.Draw(im)
    for _ in range(14):
        x, y, s = r.randint(0, w) + shift, r.randint(0, h), r.randint(30, 260)
        (d.ellipse if r.random() < .5 else d.rectangle)([x, y, x + s, y + int(s * r.uniform(.4, 1.3))], fill=c())
    for _ in range(25): d.line([r.randint(0, w), r.randint(0, h), r.randint(0, w), r.randint(0, h)], fill=c(), width=r.randint(1, 6))
    return im.filter(ImageFilter.GaussianBlur(blur)) if blur else im
def gps_ifd(lat, lon):
    def dms(x): x = abs(x); d = int(x); m = int((x - d) * 60); return (float(d), float(m), round(((x - d) * 60 - m) * 60, 3))
    return {1: "N" if lat >= 0 else "S", 2: dms(lat), 3: "E" if lon >= 0 else "W", 4: dms(lon)}
def exif(when=None, gps=None, model="Pixel 8", make="Google", orient=None, offset="+02:00"):
    e = Image.Exif(); e[0x010F], e[0x0110] = make, model
    if orient: e[0x0112] = orient
    if when:
        s = when.strftime("%Y:%m:%d %H:%M:%S"); e[0x0132] = s; i = e.get_ifd(0x8769); i[0x9003] = i[0x9004] = s
        if offset: i[0x9011] = offset
    if gps: e.get_ifd(0x8825).update(gps_ifd(*gps))
    return e
def put(path, data, when=None):
    path = Path(path); os.makedirs(lp(path.parent), exist_ok=True)
    with open(lp(path), "wb") as f: f.write(data)
    if when: os.utime(lp(path), (when.timestamp(),) * 2)
    return path
def jpg(path, seed, when=None, gps=None, touch=None, q=86, size=(1000, 750), shift=0, blur=0, orient=None, model="Pixel 8", strip=False, fmt="JPEG"):
    b = io.BytesIO(); kw = {} if strip else {"exif": exif(when, gps, model=model, orient=orient)}
    scene(seed, *size, shift=shift, blur=blur).save(b, fmt, quality=q, **kw); return put(path, b.getvalue(), touch or when)
def video(ff, path, secs=3, when=None, gps=None, codec=("libx264", "-pix_fmt", "yuv420p"), extra=(), src="testsrc2"):
    os.makedirs(lp(Path(path).parent), exist_ok=True); m = []
    if when: m += ["-metadata", "creation_time=" + when.strftime("%Y-%m-%dT%H:%M:%SZ")]
    if gps: m += ["-metadata", "location=%+.4f%+.4f/" % gps]
    subprocess.run([ff, "-v", "error", "-y", "-f", "lavfi", "-i", f"{src}=size=640x360:rate=15", "-f", "lavfi", "-i", "sine=frequency=440", "-t", str(secs), "-c:v", *codec, *m, *extra, str(path)], check=True)
    if when: os.utime(path, (when.timestamp(),) * 2)
GARDA, BERLIN, ROME, NYC, TOKYO = (45.8850, 10.8410), (52.5200, 13.4050), (41.8902, 12.4922), (40.7580, -73.9855), (35.6762, 139.6503)
def text_png(path, lines, when):
    im = Image.new("RGB", (1080, 1400), "white"); f = ImageFont.load_default(size=64)
    for i, l in enumerate(lines): ImageDraw.Draw(im).text((60, 120 + i * 130), l, fill="black", font=f)
    b = io.BytesIO(); im.save(b, "PNG"); put(path, b.getvalue(), when)
def library(root, ff, n_home=90, odd=True, videos=True):
    """A phone backup. Returns facts to check against."""
    root = Path(root); cam = root / "DCIM" / "Camera"; r = random.Random(7); facts = {}
    def name(t, pre="IMG"): return f"{pre}_{t:%Y%m%d_%H%M%S}.jpg"
    def near(p, d=.01): return (p[0] + r.uniform(-d, d), p[1] + r.uniform(-d, d))
    s = 1000
    for i in range(n_home):                                    # everyday photos at home, 2019-2025
        t = datetime(2019, 1, 5, 9) + timedelta(days=i * 26 + r.randint(0, 5), minutes=r.randint(0, 600)); s += 1; jpg(cam / name(t), s, t, near(BERLIN))
    for day in range(5):                                       # a trip: Riva del Garda, 2-6 Aug 2024
        for k in range(7): t = datetime(2024, 8, 2 + day, 9 + k, r.randint(0, 59), r.randint(0, 59)); s += 1; jpg(cam / name(t), s, t, near(GARDA))
    for day in range(3):                                       # Rome, April 2023
        for k in range(6): t = datetime(2023, 4, 14 + day, 10 + k, r.randint(0, 59), 5); s += 1; jpg(cam / name(t), s, t, near(ROME))
    for p, t in ((NYC, datetime(2022, 10, 3, 12)), (TOKYO, datetime(2019, 11, 20, 12))):
        for k in range(8): u = t + timedelta(hours=k * 5); s += 1; jpg(cam / name(u), s, u, near(p))
    t = datetime(2025, 5, 10, 15, 0, 0)                        # a burst of 5: the second is the sharp one
    for k in range(5): u = t + timedelta(seconds=k); jpg(cam / name(u), 5000, u, BERLIN, shift=k * 3, blur=0 if k == 1 else 3, q=92)
    wa = root / "WhatsApp" / "Media" / "WhatsApp Images"
    for k in range(6): t = datetime(2024, 8, 3, 12) + timedelta(days=k); jpg(wa / f"IMG-{t:%Y%m%d}-WA{k:04d}.jpg", 6000 + k, strip=True, touch=t)
    jpg(wa / "IMG-20240802-WA0099.jpg", 1000 + n_home + 1, strip=True, touch=datetime(2024, 8, 2, 20), size=(600, 450), q=60)   # a small copy of the first Garda photo
    text_png(root / "Pictures" / "Screenshots" / "Screenshot_20230612-101500.png", ["Rechnung 4711", "Stadtwerke Musterstadt", "Betrag 88,20 EUR"], datetime(2023, 6, 12, 10, 15))
    text_png(root / "Pictures" / "Screenshots" / "Screenshot_20240105-120000.png", ["Boarding pass", "Gate B42 Seat 17C", "Flight XY1234"], datetime(2024, 1, 5, 12))
    (root / "Backup old").mkdir(parents=True, exist_ok=True)   # exact copies
    for f in sorted(cam.glob("*.jpg"))[:10]: put(root / "Backup old" / f.name, f.read_bytes(), datetime.fromtimestamp(f.stat().st_mtime))
    pro = root / "Pro"; t = datetime(2024, 9, 14, 10)          # RAW + JPEG + sidecar, Live Photo, edit with its original
    jpg(pro / "IMG_5001.JPG", 7001, t, BERLIN, model="Canon EOS R6"); b = io.BytesIO(); scene(7001).save(b, "TIFF", exif=exif(t, BERLIN, "Canon EOS R6", "Canon")); put(pro / "IMG_5001.dng", b.getvalue(), t)
    put(pro / "IMG_5001.xmp", b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"/></x:xmpmeta>', t)
    jpg(pro / "IMG_5002.jpg", 7002, t + timedelta(minutes=3), BERLIN); jpg(pro / "IMG_5002-edited.jpg", 7002, t + timedelta(minutes=3), BERLIN, q=70)
    try:
        import pillow_heif; pillow_heif.register_heif_opener()
        b = io.BytesIO(); scene(7003).save(b, "HEIF", quality=80, exif=exif(t + timedelta(hours=1), BERLIN, "iPhone 15", "Apple").tobytes()); put(pro / "IMG_6001.HEIC", b.getvalue(), t + timedelta(hours=1))
        put(pro / "IMG_6001.AAE", b"<?xml version='1.0'?><plist/>", t)
    except Exception as e: print("no heic:", e)
    if videos:
        video(ff, cam / "VID_20240804_110000.mp4", 6, datetime(2024, 8, 4, 9), GARDA); video(ff, pro / "IMG_6001.MOV", 2, t + timedelta(hours=1))
        video(ff, root / "Videos" / "old camera.avi", 3, None, codec=("mpeg4",)); video(ff, root / "Videos" / "film.mkv", 3, None)
        video(ff, root / "Videos" / "hevc.mp4", 3, datetime(2023, 7, 1, 10), codec=("libx265", "-tag:v", "hvc1", "-x265-params", "log-level=error"))
        video(ff, root / "WhatsApp" / "Media" / "WhatsApp Video" / "VID-20240804-WA0003.mp4", 3)
    jpg(root / "Scans" / "no date here.jpg", 8001, strip=True, touch=datetime(2021, 2, 3)); jpg(root / "Scans" / "rotated.jpg", 8002, datetime(2021, 5, 1, 8), orient=6)
    if odd:
        o = root / "Odd names"; t = datetime(2022, 3, 4, 12); NAMES = ["Ünïcödé Müller & Söhne (1).jpg", "日本語の写真.jpg", "🎉 party 🎈.jpg", "100% #1 'quoted'.jpg", "a;b=c+d,[e]{f}.JPEG", "dots...and   spaces.Jpg", "عربي.jpg", "e\u0301 decomposed.jpg", "é composed.jpg"]
        for k, n in enumerate(NAMES): jpg(o / n, 9000 + k, t + timedelta(minutes=k * 50))
        long = o
        for k in range(8): long = long / ("a very long folder name to go past the old limit " + str(k))
        jpg(long / "deep photo.jpg", 9100, t + timedelta(days=3)); facts["long"] = len(str(long / "deep photo.jpg"))
        ro = jpg(o / "read only.jpg", 9101, t + timedelta(days=4)); os.chmod(ro, 0o444)
        bad = root / "Broken"; good = (cam / sorted(os.listdir(cam))[0]).read_bytes()
        put(bad / "empty.jpg", b"", t); put(bad / "cut off.jpg", good[:len(good) // 3], t); put(bad / "text.jpg", b"this is not a picture", t); put(bad / "noise.mp4", os.urandom(50000), t); put(bad / "noise.heic", os.urandom(50000), t)
        put(root / "Android" / "media" / ".nomedia", b""); jpg(root / "Android" / "media" / "hidden.jpg", 9200, t)
        put(root / "notes.txt", b"hello", t); put(root / "Documents" / "letter.pdf", b"%PDF-1.4", t)
    return facts
