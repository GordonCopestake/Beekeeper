import io

from PIL import Image, ImageOps
from pillow_heif import from_pillow, register_heif_opener


def test_real_heic_round_trip():
    """Proves the deployed codec can encode and decode an actual HEIC payload."""
    source = Image.new("RGB", (48, 72), "gold")
    encoded = io.BytesIO()
    from_pillow(source).save(encoded, quality=80)

    register_heif_opener()
    decoded = Image.open(io.BytesIO(encoded.getvalue()))
    decoded.load()
    oriented = ImageOps.exif_transpose(decoded).convert("RGB")

    assert encoded.getvalue()[4:12] in (b"ftypheic", b"ftypheix", b"ftypmif1")
    assert oriented.size == (48, 72)
