from datetime import datetime
from pathlib import Path

from PIL import Image

from photomind.media import exif
from tests.conftest import make_jpeg


def test_exif_date_offset_gps(tmp_path: Path) -> None:
    p = make_jpeg(tmp_path / "a.jpg", taken=datetime(2023, 7, 14, 15, 30), gps=(52.23, 21.01))
    with Image.open(p) as img:
        info = exif.extract(img, p.name, 0)
    assert info.taken_source == "exif"
    assert info.taken_offset == 120
    # 15:30 at +02:00 == 13:30 UTC
    assert info.taken_at == int(datetime.fromisoformat("2023-07-14T13:30:00+00:00").timestamp() * 1000)
    assert info.camera_make == "TestCam"
    assert info.gps_lat is not None and abs(info.gps_lat - 52.23) < 0.01
    assert info.gps_lon is not None and abs(info.gps_lon - 21.01) < 0.01


def test_filename_date_fallback(tmp_path: Path) -> None:
    p = make_jpeg(tmp_path / "IMG_20190102_101112.jpg")
    with Image.open(p) as img:
        info = exif.extract(img, p.name, 0)
    assert info.taken_source == "filename"
    assert info.taken_at == int(datetime.fromisoformat("2019-01-02T10:11:12+00:00").timestamp() * 1000)


def test_mtime_fallback(tmp_path: Path) -> None:
    p = make_jpeg(tmp_path / "holiday.jpg")
    with Image.open(p) as img:
        info = exif.extract(img, p.name, 1_600_000_000_000_000_000)
    assert info.taken_source == "mtime"
    assert info.taken_at == 1_600_000_000_000


def test_filename_patterns() -> None:
    assert exif.date_from_filename("PXL_20230714_153012345.jpg") == datetime(2023, 7, 14, 15, 30, 12)
    assert exif.date_from_filename("2021-12-24 18.05.01.jpg") == datetime(2021, 12, 24, 18, 5, 1)
    assert exif.date_from_filename("IMG-20200301-WA0001.jpg") == datetime(2020, 3, 1)
    assert exif.date_from_filename("DSC_1234.jpg") is None
    assert exif.date_from_filename("20991301_000000.jpg") is None  # invalid month / future
