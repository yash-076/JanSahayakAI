"""EXIF GPS and timestamp extraction using Pillow only."""

from datetime import datetime, timezone
from io import BytesIO
from typing import Any, BinaryIO

from PIL import ExifTags, Image


def _rational_to_float(val: Any) -> float:
    """Convert a Pillow IFDRational or (num, den) tuple to float."""
    if isinstance(val, tuple) and len(val) == 2:
        num, den = val
        return float(num) / float(den) if den else 0.0
    return float(val)


def _dms_to_decimal(dms: Any, ref: str | bytes | None) -> float | None:
    """Convert (degrees, minutes, seconds) and N/S/E/W ref to signed decimal degrees."""
    if not dms or len(dms) != 3:
        return None
    deg = _rational_to_float(dms[0])
    minutes = _rational_to_float(dms[1])
    sec = _rational_to_float(dms[2])
    decimal = deg + (minutes / 60.0) + (sec / 3600.0)
    if isinstance(ref, bytes):
        ref = ref.decode("ascii", errors="ignore")
    if ref in ("S", "W"):
        decimal = -decimal
    return round(decimal, 7)


def read_exif(file: bytes | BinaryIO) -> dict[str, Any]:
    """Extract {lat, lng, taken_at} from image EXIF; missing fields return None."""
    result: dict[str, Any] = {"lat": None, "lng": None, "taken_at": None}
    try:
        stream = BytesIO(file) if isinstance(file, (bytes, bytearray)) else file
        with Image.open(stream) as img:
            exif = img.getexif()
            if not exif:
                return result

            gps_ifd = exif.get_ifd(ExifTags.IFD.GPSInfo)
            if gps_ifd:
                lat = _dms_to_decimal(gps_ifd.get(2), gps_ifd.get(1))
                lng = _dms_to_decimal(gps_ifd.get(4), gps_ifd.get(3))
                result["lat"] = lat
                result["lng"] = lng

            exif_ifd = exif.get_ifd(ExifTags.IFD.Exif)
            dt_raw = (
                (exif_ifd.get(36867) if exif_ifd else None)  # DateTimeOriginal
                or (exif_ifd.get(36868) if exif_ifd else None)  # DateTimeDigitized
                or exif.get(306)  # DateTime
            )
            if isinstance(dt_raw, bytes):
                dt_raw = dt_raw.decode("ascii", errors="ignore")
            if isinstance(dt_raw, str) and dt_raw.strip():
                parsed = datetime.strptime(dt_raw.strip(), "%Y:%m:%d %H:%M:%S")
                result["taken_at"] = parsed.replace(tzinfo=timezone.utc)
    except Exception:
        return result

    return result
