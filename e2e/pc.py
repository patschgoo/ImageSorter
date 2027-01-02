"""The PC app's server for the Android test runs: a real AppServer, its phone page on this machine's own address
(the emulator reaches it as 10.0.2.2). Usage: pc.py <data dir> <library dir> <url file>"""
import json, signal, sys, threading
from pathlib import Path
from imagesorter.server import AppServer

data, lib, out = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
lib.mkdir(parents=True, exist_ok=True)
s = AppServer(data, phone_host="127.0.0.1")
s.start()
out.write_text(json.dumps({"url": f"http://127.0.0.1:{s.port}", "token": s.token}))
print("PC app up", s.url, flush=True)
stop = threading.Event()
signal.signal(signal.SIGTERM, lambda *_: stop.set())
stop.wait()
s.stop()
