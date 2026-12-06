"""Model download: resume, checksum, cancel, against a small local web server."""

from __future__ import annotations

import hashlib
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

import pytest

from imagesorter.ai import models as ai_models
from imagesorter.ai.models import Downloader, ModelFile, ModelSpec

A = bytes(range(256)) * 4096         # 1 MiB
B = b"tokenizer" * 1000


def spec_for(files: dict[str, bytes], sha_override: dict[str, str] | None = None) -> ModelSpec:
    sha_override = sha_override or {}
    return ModelSpec(
        id="tiny", title="Tiny", blurb="", repo="test/tiny", revision="abc",
        files=tuple(
            ModelFile(name, f"onnx/{name}", len(data), sha_override.get(name, hashlib.sha256(data).hexdigest()))
            for name, data in files.items()
        ),
        image_size=16, dim=8, logit_scale=10.0, logit_bias=-10.0,
    )


class Files:
    """What the fake server serves, and how it misbehaves."""

    def __init__(self, files: dict[str, bytes]):
        self.files = files
        self.ranges: list[str | None] = []
        self.ignore_range = False
        self.drop_after: int | None = None   # close the connection after this many bytes, once
        self.slow = False


@pytest.fixture
def web():
    files = Files({})

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def do_GET(self):
            name = urlparse(self.path).path.rsplit("/", 1)[-1]
            data = files.files.get(name)
            if data is None:
                self.send_error(404)
                return
            rng = self.headers.get("Range")
            files.ranges.append(rng)
            start = 0
            if rng and not files.ignore_range:
                start = int(rng.split("=")[1].split("-")[0])
                self.send_response(206)
                self.send_header("Content-Range", f"bytes {start}-{len(data) - 1}/{len(data)}")
            else:
                self.send_response(200)
            body = data[start:]
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if files.drop_after is not None:
                cut, files.drop_after = files.drop_after, None
                self.wfile.write(body[:cut])
                self.wfile.flush()
                self.close_connection = True
                self.connection.shutdown(2)
                return
            for i in range(0, len(body), 65536):
                if files.slow:
                    time.sleep(0.02)
                self.wfile.write(body[i:i + 65536])

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    httpd.handle_error = lambda request, address: None  # a cancelled download breaks the pipe: expected
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"

    def opener(req, timeout=60):
        local = urllib.request.Request(base + urlparse(req.full_url).path, headers=dict(req.header_items()))
        return urllib.request.urlopen(local, timeout=timeout)

    files.opener = opener
    yield files
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.delenv("IMAGESORTER_MODELS", raising=False)
    monkeypatch.setattr(ai_models.time, "sleep", lambda s: None)


def test_download_and_ready(tmp_path, web):
    web.files = {"vision.onnx": A, "tokenizer.json": B}
    spec = spec_for(web.files)
    d = Downloader(tmp_path, opener=web.opener)
    assert not ai_models.is_ready(tmp_path, spec)
    d.download(spec)
    assert ai_models.is_ready(tmp_path, spec)
    folder = ai_models.model_dir(tmp_path, spec)
    assert (folder / "vision.onnx").read_bytes() == A
    assert not list(folder.glob("*.part"))
    # A second time nothing is fetched again.
    web.ranges.clear()
    d.download(spec)
    assert web.ranges == []


def test_download_resumes_a_partial_file(tmp_path, web):
    web.files = {"vision.onnx": A}
    spec = spec_for(web.files)
    folder = ai_models.model_dir(tmp_path, spec)
    folder.mkdir(parents=True)
    (folder / "vision.onnx.part").write_bytes(A[:300_000])
    Downloader(tmp_path, opener=web.opener).download(spec)
    assert web.ranges == ["bytes=300000-"]
    assert (folder / "vision.onnx").read_bytes() == A


def test_download_starts_over_when_the_server_ignores_resume(tmp_path, web):
    web.files = {"vision.onnx": A}
    web.ignore_range = True
    spec = spec_for(web.files)
    folder = ai_models.model_dir(tmp_path, spec)
    folder.mkdir(parents=True)
    (folder / "vision.onnx.part").write_bytes(A[:1000])
    Downloader(tmp_path, opener=web.opener).download(spec)
    assert (folder / "vision.onnx").read_bytes() == A


def test_dropped_connection_is_resumed(tmp_path, web):
    web.files = {"vision.onnx": A}
    web.drop_after = 200_000
    spec = spec_for(web.files)
    Downloader(tmp_path, opener=web.opener).download(spec)
    assert web.ranges[0] is None and web.ranges[1].startswith("bytes=") and web.ranges[1] != "bytes=0-"
    assert (ai_models.model_dir(tmp_path, spec) / "vision.onnx").read_bytes() == A


def test_damaged_download_is_thrown_away(tmp_path, web):
    web.files = {"vision.onnx": A}
    spec = spec_for(web.files, sha_override={"vision.onnx": "0" * 64})
    d = Downloader(tmp_path, opener=web.opener)
    with pytest.raises(OSError, match="damaged"):
        d.download(spec)
    folder = ai_models.model_dir(tmp_path, spec)
    assert not (folder / "vision.onnx").exists() and not (folder / "vision.onnx.part").exists()
    assert not ai_models.is_ready(tmp_path, spec)


def test_background_download_reports_progress_and_finishes(tmp_path, web):
    web.files = {"vision.onnx": A, "tokenizer.json": B}
    spec = spec_for(web.files)
    d = Downloader(tmp_path, opener=web.opener)
    finished = []
    d.on_finished = finished.append
    assert d.start(spec)
    deadline = time.time() + 20
    while d.is_running() and time.time() < deadline:
        time.sleep(0.02)
    snap = d.snapshot()
    assert not snap["running"] and snap["error"] is None and snap["done"] == snap["total"] == len(A) + len(B)
    assert finished == [spec]


def test_cancel_stops_without_finishing(tmp_path, web):
    web.files = {"vision.onnx": A * 8}
    web.slow = True
    spec = spec_for(web.files)
    d = Downloader(tmp_path, opener=web.opener)
    d.CHUNK = 65536
    finished = []
    d.on_finished = finished.append
    d.start(spec)
    while d.snapshot()["done"] == 0:
        time.sleep(0.01)
    d.cancel(wait=10)
    assert not d.is_running() and d.snapshot()["error"] is None
    assert finished == [] and not ai_models.is_ready(tmp_path, spec)


def test_missing_file_gives_a_readable_error(tmp_path, web):
    web.files = {}
    spec = spec_for({"vision.onnx": A})
    d = Downloader(tmp_path, opener=web.opener)
    d.start(spec)
    d._thread.join(20)
    assert "answered 404" in d.snapshot()["error"]


def test_model_specs_are_pinned():
    for spec in ai_models.MODELS.values():
        assert len(spec.revision) == 40
        assert all(len(f.sha256) == 64 and f.size > 0 for f in spec.files)
        assert {f.name for f in spec.files} == {"vision.onnx", "text.onnx", "tokenizer.json"}
        assert 0.0 < spec.floor < 0.2
