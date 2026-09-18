"""User-uploaded images: validate, strip metadata, store once.

An image a patient sends is untrusted input at a trust boundary, so it is checked by content rather
than by what the client claims, and re-encoded so EXIF (camera, GPS, timestamps) never reaches disk
or the LLM. Stored by content hash under data/uploads, so the same X-ray sent twice costs one file
and a reload can show it again.
"""
import base64
import binascii
import hashlib
import io

from PIL import Image

from app.core.config import settings

MAX_BYTES = 8 * 1024 * 1024  # 8 MB; the UI already refuses larger
MAX_SIDE = 1600  # bigger buys nothing: the model sees a fixed token cost per image either way
ALLOWED = {"JPEG", "PNG", "WEBP", "GIF"}


class ImageRejected(ValueError):
    """The upload isn't an image we will accept."""


def store_data_url(data_url: str) -> str:
    """Validate a base64 data URL and save it. Returns the stored filename.

    Raises ImageRejected with a message safe to show the user.
    """
    try:
        raw = base64.b64decode(data_url.split(",", 1)[1], validate=True)
    except (IndexError, binascii.Error):
        raise ImageRejected("That doesn't look like an image.")

    if len(raw) > MAX_BYTES:
        raise ImageRejected("That image is too large (limit 8 MB).")

    try:
        image = Image.open(io.BytesIO(raw))
        image.verify()  # checks the file really is the format its bytes claim
        image = Image.open(io.BytesIO(raw))  # verify() exhausts the file, so reopen
    except Exception:
        raise ImageRejected("That file isn't a readable image.")

    if image.format not in ALLOWED:
        raise ImageRejected(f"Unsupported image type ({image.format}).")

    image = image.convert("RGB")  # drops EXIF, alpha and any embedded profile
    image.thumbnail((MAX_SIDE, MAX_SIDE))

    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    payload = buffer.getvalue()

    name = f"{hashlib.sha256(payload).hexdigest()[:32]}.png"
    settings.uploads_dir.mkdir(parents=True, exist_ok=True)
    path = settings.uploads_dir / name
    if not path.exists():
        path.write_bytes(payload)
    return name


def as_data_url(name: str) -> str | None:
    """Read a stored upload back as a data URL for the LLM. None if it's gone."""
    path = settings.uploads_dir / name
    if not path.is_file():
        return None
    return "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode()
