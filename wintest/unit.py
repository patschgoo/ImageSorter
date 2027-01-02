"""The project's own tests on Windows, from the 0.17.1 source."""
import os, subprocess, sys
r = lambda *c, **k: subprocess.run(c, **k).returncode
r("pip", "install", "-q", "uv"); r("choco", "install", "-y", "--no-progress", "exiftool", "ffmpeg", stdout=subprocess.DEVNULL); r("uv", "sync", "-q")
if os.environ.get("SUITE_N", "").startswith("models"):
    os.environ["IMAGESORTER_MODELS"] = str(os.path.abspath("../models")); r("uv", "run", "python", "-c", "from imagesorter.ai import models as m, faces as f, speech as s, sounds as so, vlm as v; d = m.Downloader('.'); [d.download(x) for x in (m.STANDARD, f.FACES, s.SMALL, so.CLAP, v.QWEN35_2B)]")
print("[   0.0] tests", flush=True); sys.exit(r("uv", "run", "pytest", "-q", "-rs", "-p", "no:cacheprovider", "--durations=8"))
