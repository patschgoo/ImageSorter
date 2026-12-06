import os

from imagesorter import content_id as cid_mod
from imagesorter.content_id import content_id

from conftest import write


def test_same_bytes_same_id(tmp_path):
    a = write(tmp_path / "a.jpg", b"hello world")
    b = write(tmp_path / "other" / "renamed.jpg", b"hello world")
    assert content_id(a) == content_id(b)
    assert content_id(a).startswith("c1:")


def test_different_bytes_different_id(tmp_path):
    a = write(tmp_path / "a.jpg", b"hello world")
    b = write(tmp_path / "b.jpg", b"hello worle")
    assert content_id(a) != content_id(b)


def test_size_is_part_of_the_id(tmp_path):
    a = write(tmp_path / "a.bin", b"\0" * 100)
    b = write(tmp_path / "b.bin", b"\0" * 101)
    assert content_id(a) != content_id(b)


def test_large_files_are_sampled(tmp_path):
    size = cid_mod.WHOLE_FILE_LIMIT * 4
    data = bytearray(os.urandom(size))
    a = write(tmp_path / "a.mp4", bytes(data))
    base = content_id(a)

    head = bytearray(data)
    head[10] ^= 0xFF
    assert content_id(write(tmp_path / "head.mp4", bytes(head))) != base

    tail = bytearray(data)
    tail[-10] ^= 0xFF
    assert content_id(write(tmp_path / "tail.mp4", bytes(tail))) != base

    inner = bytearray(data)
    off = cid_mod._offsets(size)[3][0]
    inner[off + 5] ^= 0xFF
    assert content_id(write(tmp_path / "inner.mp4", bytes(inner))) != base

    # A byte between samples is not read: that is the speed trade-off.
    gap = bytearray(data)
    gap[cid_mod.EDGE + 1000] ^= 0xFF
    assert content_id(write(tmp_path / "gap.mp4", bytes(gap))) == base
