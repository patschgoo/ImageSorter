import json
import os
import time
from datetime import datetime

import pytest

from imagesorter import jobs
from imagesorter.cli import main
from imagesorter.filenames import FilenameInfo
from imagesorter.scanner import add_root, scan_all
from imagesorter.stages import metadata
from imagesorter.stages.metadata import extract, parse_dt, pick_gps, pick_size, pick_time

from conftest import HAS_EXIFTOOL, HAS_FFMPEG, exiftool, ffmpeg

NO_NAME = FilenameInfo()


# --- pure functions ---------------------------------------------------------

def test_parse_dt():
    assert parse_dt("2023:07:14 18:22:05") == (datetime(2023, 7, 14, 18, 22, 5), None)
    assert parse_dt("2023:07:14 18:22:05+02:00") == (datetime(2023, 7, 14, 18, 22, 5), 120)
    assert parse_dt("2023-07-14T18:22:05.25Z") == (datetime(2023, 7, 14, 18, 22, 5, 250000), 0)
    assert parse_dt("2023:07:14 18:22:05-0530") == (datetime(2023, 7, 14, 18, 22, 5), -330)
    for bad in ("0000:00:00 00:00:00", "1904:01:01 00:00:00", "1970:01:01 00:00:00", "garbage", None, 5):
        assert parse_dt(bad) is None


def test_exif_time_with_offset():
    tags = {
        "EXIF:DateTimeOriginal": "2023:07:14 18:22:05",
        "EXIF:OffsetTimeOriginal": "+02:00",
        "EXIF:SubSecTimeOriginal": "37",
        "QuickTime:CreateDate": "2001:01:01 00:00:00",
    }
    t = pick_time(tags, NO_NAME, None)
    assert t["time_source"] == "exif"
    assert t["taken_local"] == "2023-07-14T18:22:05.370"
    assert t["tz_offset_min"] == 120
    assert t["taken_utc"] == "2023-07-14T16:22:05.370Z"


def test_exif_beats_filename():
    info = FilenameInfo(datetime(2024, 5, 1), False, False, "whatsapp")
    t = pick_time({"EXIF:DateTimeOriginal": "2019:01:02 03:04:05"}, info, None)
    assert t["time_source"] == "exif" and t["taken_local"] == "2019-01-02T03:04:05"


def test_phone_video_keys_creation_date():
    t = pick_time({"QuickTime:CreationDate": "2024:02:03 11:00:00+01:00", "QuickTime:CreateDate": "2024:02:03 10:00:00"}, NO_NAME, None)
    assert t == {
        "taken_local": "2024-02-03T11:00:00", "tz_offset_min": 60, "taken_utc": "2024-02-03T10:00:00Z",
        "taken_sort": "2024-02-03T11:00:00", "time_source": "quicktime",
    }


def test_video_utc_create_date():
    t = pick_time({"QuickTime:CreateDate": "2024:02:03 10:00:00"}, NO_NAME, None)
    assert t["time_source"] == "quicktime_utc"
    assert t["taken_utc"] == "2024-02-03T10:00:00Z"
    assert t["tz_offset_min"] is None  # local time is only a guess


def test_whatsapp_date_uses_mtime_time_of_day_when_same_day():
    info = FilenameInfo(datetime(2024, 5, 1), False, False, "whatsapp")
    mtime = time.mktime(datetime(2024, 5, 1, 15, 16, 17).timetuple())
    t = pick_time({}, info, mtime)
    assert t["time_source"] == "filename_date+mtime" and t["taken_local"] == "2024-05-01T15:16:17"

    later = time.mktime(datetime(2025, 1, 1, 9, 0, 0).timetuple())  # file copied months later
    t = pick_time({}, info, later)
    assert t["time_source"] == "filename_date" and t["taken_local"] == "2024-05-01T12:00:00"


def test_mtime_is_the_last_resort():
    mtime = time.mktime(datetime(2022, 3, 4, 5, 6, 7).timetuple())
    t = pick_time({}, NO_NAME, mtime)
    assert t["time_source"] == "mtime" and t["taken_local"] == "2022-03-04T05:06:07"


def test_gps_sources():
    assert pick_gps({"Composite:GPSLatitude": 48.8584, "Composite:GPSLongitude": 2.2945, "Composite:GPSAltitude": 35}) == (48.8584, 2.2945, 35.0)
    assert pick_gps({"QuickTime:GPSCoordinates": "-33.8568 151.2153 12.5"}) == (-33.8568, 151.2153, 12.5)
    assert pick_gps({"EXIF:GPSLatitude": 33.8568, "EXIF:GPSLatitudeRef": "S", "EXIF:GPSLongitude": 70.1, "EXIF:GPSLongitudeRef": "W"}) == (-33.8568, -70.1, None)
    assert pick_gps({"Composite:GPSLatitude": 0, "Composite:GPSLongitude": 0}) == (None, None, None)
    assert pick_gps({}) == (None, None, None)


def test_size_respects_rotation():
    assert pick_size({"Composite:ImageSize": "4032 3024", "EXIF:Orientation": 6}) == (3024, 4032)
    assert pick_size({"QuickTime:ImageWidth": 1920, "QuickTime:ImageHeight": 1080, "QuickTime:Rotation": 90}) == (1080, 1920)
    assert pick_size({"File:ImageWidth": 800, "File:ImageHeight": 600}) == (800, 600)


def test_extract_whatsapp_copy():
    values = extract(
        {"File:MIMEType": "image/jpeg", "File:ImageWidth": 1600, "File:ImageHeight": 1200},
        ["WhatsApp/Media/WhatsApp Images/IMG-20240501-WA0003.jpg"],
        None,
        "photo",
    )
    assert values["source_app"] == "whatsapp"
    assert values["time_source"] == "filename_date"
    assert values["gps_lat"] is None
    assert values["mime"] == "image/jpeg"


def test_extract_prefers_camera_original_name():
    values = extract(
        {"EXIF:Make": "Google"},
        ["WhatsApp/Media/WhatsApp Images/Sent/IMG-20240501-WA0003.jpg", "DCIM/Camera/PXL_20240501_103045123.jpg"],
        None,
        "photo",
    )
    assert values["source_app"] == "camera"
    assert values["time_source"] == "filename_utc"
    assert values["make"] == "Google"


def test_exif_json_drops_binary_blobs():
    values = extract({"EXIF:ThumbnailImage": "(Binary data 5000 bytes, use -b option to extract)", "EXIF:Model": "X"}, ["a.jpg"], None, "photo")
    stored = json.loads(values["exif_json"])
    assert stored == {"EXIF:Model": "X"}


# --- with the real ExifTool -------------------------------------------------

needs_tools = pytest.mark.skipif(not (HAS_EXIFTOOL and HAS_FFMPEG), reason="needs exiftool and ffmpeg")


def _make_library(root):
    root.mkdir(parents=True)
    cam = root / "DCIM" / "Camera"
    cam.mkdir(parents=True)
    wa = root / "WhatsApp" / "Media" / "WhatsApp Images"
    wa.mkdir(parents=True)

    photo = cam / "PXL_20230714_162205000.jpg"
    ffmpeg("-f", "lavfi", "-i", "color=c=red:s=64x48", "-frames:v", "1", str(photo))
    exiftool(
        "-EXIF:DateTimeOriginal=2023:07:14 18:22:05", "-EXIF:OffsetTimeOriginal=+02:00",
        "-EXIF:Make=Google", "-EXIF:Model=Pixel 8", "-EXIF:Orientation#=6",
        "-GPSLatitude=48.8584", "-GPSLatitudeRef=N", "-GPSLongitude=2.2945", "-GPSLongitudeRef=E",
        str(photo),
    )

    received = wa / "IMG-20240501-WA0003.jpg"
    ffmpeg("-f", "lavfi", "-i", "color=c=blue:s=32x32", "-frames:v", "1", str(received))
    stamp = time.mktime(datetime(2024, 5, 1, 15, 16, 17).timetuple())
    os.utime(received, (stamp, stamp))

    clip = cam / "VID_20240203_110000.mp4"
    ffmpeg("-f", "lavfi", "-i", "testsrc=size=64x48:rate=10", "-t", "2", "-c:v", "mpeg4", str(clip))
    exiftool(
        "-QuickTime:CreateDate=2024:02:03 10:00:00",
        "-Keys:CreationDate=2024:02:03 11:00:00+01:00",
        "-Keys:GPSCoordinates=48.1374, 11.5755, 519",
        str(clip),
    )

    odd = root / "Ünïcödé folder" / "photo_2024-05-01_12-30-45.jpg"
    odd.parent.mkdir()
    ffmpeg("-f", "lavfi", "-i", "color=c=green:s=16x16", "-frames:v", "1", str(odd))
    return photo, received, clip, odd


@needs_tools
def test_metadata_stage_end_to_end(tmp_path, resolver, conn):
    drive = tmp_path / "phone-backup"
    photo, received, clip, odd = _make_library(drive)
    resolver.plug("vol-phone", drive)
    add_root(conn, resolver, str(drive))
    scan_all(conn, resolver)

    stats = jobs.run_stage(conn, metadata.STAGE)
    assert stats.done == 4 and stats.failed == 0

    def media(name):
        return conn.execute(
            "SELECT m.* FROM media m JOIN files f USING (content_id) WHERE f.name=?", (name,)
        ).fetchone()

    p = media(photo.name)
    assert p["time_source"] == "exif" and p["taken_local"] == "2023-07-14T18:22:05" and p["tz_offset_min"] == 120
    assert (p["gps_lat"], p["gps_lon"]) == (48.8584, 2.2945)
    assert (p["make"], p["model"]) == ("Google", "Pixel 8")
    assert (p["width"], p["height"]) == (48, 64)  # rotated
    assert p["source_app"] == "camera" and p["mime"] == "image/jpeg"

    w = media(received.name)
    assert w["source_app"] == "whatsapp"
    assert w["time_source"] == "filename_date+mtime" and w["taken_local"] == "2024-05-01T15:16:17"

    v = media(clip.name)
    assert v["kind"] == "video" and v["time_source"] == "quicktime"
    assert v["taken_local"] == "2024-02-03T11:00:00" and v["taken_utc"] == "2024-02-03T10:00:00Z"
    assert v["duration_s"] == pytest.approx(2.0, abs=0.2)
    assert (v["gps_lat"], v["gps_lon"]) == (48.1374, 11.5755)

    t = media(odd.name)
    assert t["source_app"] == "telegram" and t["time_source"] == "filename"
    assert t["taken_local"] == "2024-05-01T12:30:45"


@needs_tools
def test_cli_end_to_end(tmp_path, capsys):
    lib = tmp_path / "lib"
    _make_library(lib)
    data = tmp_path / "data"
    assert main(["--data-dir", str(data), "add-root", str(lib)]) == 0
    out = capsys.readouterr().out
    assert "Found 4 photos and videos: 4 new" in out

    assert main(["--data-dir", str(data), "run"]) == 0
    assert main(["--data-dir", str(data), "status"]) == 0
    out = capsys.readouterr().out
    assert "metadata: 4 done" in out
    assert "whatsapp 1" in out and "telegram 1" in out

    assert main(["--data-dir", str(data), "inspect", str(lib / "WhatsApp" / "Media" / "WhatsApp Images" / "IMG-20240501-WA0003.jpg")]) == 0
    out = capsys.readouterr().out
    assert "source_app:    whatsapp" in out and "step metadata v1: done" in out

    # Rescan: nothing new, nothing to do.
    assert main(["--data-dir", str(data), "scan"]) == 0
    out = capsys.readouterr().out
    assert "0 new, 0 changed, 4 unchanged" in out


def test_length_of_mkv_and_webm_from_ffmpeg(conn):
    assert metadata.pick_duration({"Matroska:Duration": "00:01:04.500000000"}) == 64.5
    assert metadata.pick_duration({"Matroska:Duration": 7.25}) == 7.25
    assert metadata.pick_duration({"Matroska:Duration": "soon"}) is None
    # Read by an older version: filled in from the kept tags, without reading the file again.
    conn.execute("INSERT INTO media(content_id, kind, size, created_at, exif_json) VALUES ('c1:v', 'video', 1, 0, ?)",
                 ('{"Matroska:Duration":"00:00:04.000000000"}',))
    assert metadata.fill_lengths(conn) == 1 and metadata.fill_lengths(conn) == 0
    assert conn.execute("SELECT duration_s FROM media").fetchone()[0] == 4.0
