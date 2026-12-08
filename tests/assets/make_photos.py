"""Generate the 4 JPEG+EXIF photo pairs for the Phase 3 verification demo."""

from datetime import datetime, timedelta, timezone
from fractions import Fraction
from io import BytesIO
from pathlib import Path

from PIL import ExifTags, Image


def _to_dms(deg_float: float) -> tuple[Fraction, Fraction, Fraction]:
    d = int(abs(deg_float))
    rem = (abs(deg_float) - d) * 60.0
    m = int(rem)
    s = int(round((rem - m) * 60.0 * 100))
    return (Fraction(d, 1), Fraction(m, 1), Fraction(s, 100))


def make_jpeg_bytes(
    *,
    lat: float | None = None,
    lng: float | None = None,
    taken_at: datetime | None = None,
    color: tuple[int, int, int] = (90, 160, 110),
) -> bytes:
    """Create a small JPEG image with optional EXIF GPS and DateTimeOriginal."""
    img = Image.new("RGB", (64, 64), color=color)
    exif = Image.Exif()
    if lat is not None and lng is not None:
        exif[ExifTags.IFD.GPSInfo] = {
            1: "N" if lat >= 0 else "S",
            2: _to_dms(lat),
            3: "E" if lng >= 0 else "W",
            4: _to_dms(lng),
        }
    if taken_at is not None:
        exif[ExifTags.IFD.Exif] = {
            36867: taken_at.astimezone(timezone.utc).strftime("%Y:%m:%d %H:%M:%S")
        }
    buf = BytesIO()
    img.save(buf, format="JPEG", exif=exif)
    return buf.getvalue()


def generate_demo_photos(
    out_dir: str | Path = "tests/assets/photos",
    lat: float = 26.4499,
    lng: float = 80.3319,
    now: datetime | None = None,
) -> dict[str, Path]:
    """Write before.jpg plus good, wrong_location, wrong_timestamp, and no_exif after photos."""
    ref_now = now or datetime.now(timezone.utc)
    target = Path(out_dir)
    target.mkdir(parents=True, exist_ok=True)

    files = {
        "before": make_jpeg_bytes(lat=lat, lng=lng, taken_at=ref_now - timedelta(hours=3), color=(150, 80, 60)),
        "after_good": make_jpeg_bytes(lat=lat + 0.0001, lng=lng, taken_at=ref_now - timedelta(minutes=10), color=(70, 170, 90)),
        "after_wrong_location": make_jpeg_bytes(lat=lat + 0.02, lng=lng, taken_at=ref_now - timedelta(minutes=10), color=(70, 170, 90)),
        "after_wrong_timestamp": make_jpeg_bytes(lat=lat, lng=lng, taken_at=ref_now - timedelta(days=7), color=(70, 170, 90)),
        "after_no_exif": make_jpeg_bytes(color=(70, 170, 90)),
    }
    paths: dict[str, Path] = {}
    for name, content in files.items():
        p = target / f"{name}.jpg"
        p.write_bytes(content)
        paths[name] = p
    return paths


if __name__ == "__main__":
    written = generate_demo_photos()
    for k, v in written.items():
        print(f"{k}: {v}")
