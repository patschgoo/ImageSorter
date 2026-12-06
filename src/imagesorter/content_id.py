"""Content IDs: recognise a file by what is in it, not where it is.

A moved or renamed file keeps its ID, so nothing has to be indexed again.
Small files are hashed whole. Large files are sampled (head, tail and six
evenly spaced blocks) together with their size, which is fast on USB drives
and still tells real-world media files apart.
"""

from __future__ import annotations

import hashlib
import os

from imagesorter.paths import long_path

PREFIX = "c1:"
WHOLE_FILE_LIMIT = 8 * 1024 * 1024
EDGE = 256 * 1024
BLOCK = 64 * 1024
INNER_BLOCKS = 6
CHUNK = 1024 * 1024


class FileChangedError(OSError):
    """The file changed size while it was being read (still copying or syncing)."""


def _offsets(size: int) -> list[tuple[int, int]]:
    spans = [(0, EDGE)]
    for i in range(1, INNER_BLOCKS + 1):
        off = (size * i // (INNER_BLOCKS + 1)) // 4096 * 4096
        spans.append((off, BLOCK))
    spans.append((size - EDGE, EDGE))
    return spans


def content_id(path: str | os.PathLike[str]) -> str:
    """Return the content ID of a file, for example 'c1:3f9a…'."""
    h = hashlib.blake2b(digest_size=16)
    with open(long_path(path), "rb") as f:
        size = os.fstat(f.fileno()).st_size
        h.update(size.to_bytes(8, "little"))
        if size <= WHOLE_FILE_LIMIT:
            read = 0
            while chunk := f.read(CHUNK):
                h.update(chunk)
                read += len(chunk)
            if read != size:
                raise FileChangedError(f"{path} changed while it was read")
        else:
            for off, length in _offsets(size):
                f.seek(off)
                data = f.read(length)
                if len(data) != length:
                    raise FileChangedError(f"{path} changed while it was read")
                h.update(data)
        if os.fstat(f.fileno()).st_size != size:
            raise FileChangedError(f"{path} changed while it was read")
    return PREFIX + h.hexdigest()
