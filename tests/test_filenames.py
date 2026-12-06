from datetime import datetime

import pytest

from imagesorter.filenames import classify, is_messaging, parse_name


@pytest.mark.parametrize(
    "name, taken, has_time, is_utc, source",
    [
        ("IMG-20240501-WA0003.jpg", datetime(2024, 5, 1), False, False, "whatsapp"),
        ("VID-20231224-WA0012.mp4", datetime(2023, 12, 24), False, False, "whatsapp"),
        ("STK-20240101-WA0001.webp", datetime(2024, 1, 1), False, False, "sticker"),
        ("WhatsApp Image 2024-05-01 at 13.05.33.jpeg", datetime(2024, 5, 1, 13, 5, 33), True, False, "whatsapp"),
        ("WhatsApp Image 2024-05-01 at 1.05.33 PM (1).jpeg", datetime(2024, 5, 1, 13, 5, 33), True, False, "whatsapp"),
        ("WhatsApp Video 2024-05-01 at 12.05.33 AM.mp4", datetime(2024, 5, 1, 0, 5, 33), True, False, "whatsapp"),
        ("photo_2024-05-01_12-30-45.jpg", datetime(2024, 5, 1, 12, 30, 45), True, False, "telegram"),
        ("video_2024-05-01_12-30-45.mp4", datetime(2024, 5, 1, 12, 30, 45), True, False, "telegram"),
        ("photo_12@01-05-2024_12-30-45.jpg", datetime(2024, 5, 1, 12, 30, 45), True, False, "telegram"),
        ("signal-2024-05-01-123045.jpg", datetime(2024, 5, 1, 12, 30, 45), True, False, "signal"),
        ("signal-2024-05-01-12-30-45-123.jpg", datetime(2024, 5, 1, 12, 30, 45), True, False, "signal"),
        ("Screenshot_20240501-123045.png", datetime(2024, 5, 1, 12, 30, 45), True, False, "screenshot"),
        ("Screenshot_2024-05-01-12-30-45-123_com.whatsapp.jpg", datetime(2024, 5, 1, 12, 30, 45), True, False, "screenshot"),
        ("Screenshot 2024-05-01 123045.png", datetime(2024, 5, 1, 12, 30, 45), True, False, "screenshot"),
        ("Screen Shot 2019-05-01 at 1.00.00 PM.png", datetime(2019, 5, 1, 13, 0, 0), True, False, "screenshot"),
        ("Screenshot (12).png", None, False, False, "screenshot"),
        ("PXL_20240501_103045123.jpg", datetime(2024, 5, 1, 10, 30, 45), True, True, "camera"),
        ("IMG_20240501_123045.jpg", datetime(2024, 5, 1, 12, 30, 45), True, False, "camera"),
        ("VID_20240501_123045_123.mp4", datetime(2024, 5, 1, 12, 30, 45), True, False, "camera"),
        ("20240501_123045.jpg", datetime(2024, 5, 1, 12, 30, 45), True, False, "camera"),
        ("IMG20240501123045.jpg", datetime(2024, 5, 1, 12, 30, 45), True, False, "camera"),
        ("FB_IMG_1714564800000.jpg", datetime(2024, 5, 1, 12, 0, 0), True, True, "messenger"),
        ("1714564800000.jpg", datetime(2024, 5, 1, 12, 0, 0), True, True, None),
        ("holiday 2023-08-14 15.30.12.jpg", datetime(2023, 8, 14, 15, 30, 12), True, False, None),
        ("scan 2001-02-03.jpg", datetime(2001, 2, 3), False, False, None),
        ("DSC_0001.JPG", None, False, False, None),
        ("IMG-99999999-WA0001.jpg", None, False, False, "whatsapp"),
    ],
)
def test_parse_name(name, taken, has_time, is_utc, source):
    info = parse_name(name)
    assert info.taken == taken
    assert info.has_time == has_time
    assert info.is_utc == is_utc
    assert info.source_app == source


def test_invalid_dates_are_ignored():
    assert parse_name("IMG_20241332_123045.jpg").taken is None   # month 13
    assert parse_name("IMG_18000101_000000.jpg").taken is None   # too old for a phone name


@pytest.mark.parametrize(
    "rel, source",
    [
        ("WhatsApp/Media/WhatsApp Images/IMG-20240501-WA0003.jpg", "whatsapp"),
        ("WhatsApp/Media/WhatsApp Images/Sent/IMG-20240501-WA0003.jpg", "whatsapp"),
        ("WhatsApp/Media/WhatsApp Stickers/3f9a.webp", "sticker"),
        ("Pictures/Telegram/IMG_20240501_123045_123.jpg", "telegram"),
        ("Telegram/Telegram Video/5_123.mp4", "telegram"),
        ("DCIM/Camera/PXL_20240501_103045123.jpg", "camera"),
        ("DCIM/Screenshots/random.png", "screenshot"),
        ("Download/IMG_20240501_123045.jpg", "download"),
        ("Phone backup/2024/IMG_20240501_123045.jpg", "camera"),
        ("misc/random.jpg", None),
        # The name of a messaging app beats the folder it was saved into.
        ("DCIM/Camera/IMG-20240501-WA0003.jpg", "whatsapp"),
    ],
)
def test_classify(rel, source):
    assert classify(rel) == source


def test_is_messaging():
    assert is_messaging("whatsapp") and is_messaging("telegram")
    assert not is_messaging("camera") and not is_messaging(None)
