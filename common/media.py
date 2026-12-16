"""
Image upload sanitization: strip EXIF/GPS and enforce size limits.

Uses Pillow (required by Django ImageField). No image-variant generation —
callers store a single cleaned original; responsive sizes are a frontend concern.
"""

from __future__ import annotations

from io import BytesIO

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile
from PIL import Image, UnidentifiedImageError


def _max_bytes() -> int:
    return int(getattr(settings, "MEDIA_IMAGE_MAX_BYTES", 5 * 1024 * 1024))


def _max_dimension() -> int:
    return int(getattr(settings, "MEDIA_IMAGE_MAX_DIMENSION", 4096))


def sanitize_image_file(uploaded_file, *, field_name: str = "image"):
    """
    Validate size/dimensions and return a ContentFile with EXIF stripped.

    Passes through None. Raises ValidationError on failure.
    """
    if uploaded_file is None:
        return None

    size = getattr(uploaded_file, "size", None)
    if size is not None and size > _max_bytes():
        raise ValidationError(
            {field_name: f"Image exceeds maximum size of {_max_bytes()} bytes."}
        )

    name = getattr(uploaded_file, "name", "upload.jpg") or "upload.jpg"
    try:
        uploaded_file.seek(0)
    except Exception:
        pass

    try:
        image = Image.open(uploaded_file)
        image.load()
    except UnidentifiedImageError as exc:
        raise ValidationError({field_name: "Upload is not a valid image."}) from exc

    width, height = image.size
    max_dim = _max_dimension()
    if width > max_dim or height > max_dim:
        raise ValidationError(
            {
                field_name: (
                    f"Image dimensions {width}x{height} exceed maximum "
                    f"{max_dim}x{max_dim} pixels."
                )
            }
        )

    fmt = (image.format or "JPEG").upper()
    if fmt == "JPG":
        fmt = "JPEG"

    output = BytesIO()
    save_kwargs: dict = {}
    working = image

    if fmt in {"JPEG", "JPG"}:
        if working.mode not in ("RGB", "L"):
            working = working.convert("RGB")
        save_kwargs.update({"quality": 90, "optimize": True})
        # Explicit empty EXIF container — drops GPS and other metadata.
        working.save(output, format="JPEG", exif=b"", **save_kwargs)
        ext = ".jpg"
        content_type = "image/jpeg"
    elif fmt == "PNG":
        # PNG has no EXIF in the same sense; re-encode drops ancillary chunks
        # that may hold location (e.g. some editors store zTXt metadata).
        if working.mode not in ("RGB", "RGBA", "L", "LA", "P"):
            working = working.convert("RGBA")
        working.save(output, format="PNG", optimize=True)
        ext = ".png"
        content_type = "image/png"
    elif fmt == "WEBP":
        working.save(output, format="WEBP", quality=90, method=4, exif=b"")
        ext = ".webp"
        content_type = "image/webp"
    else:
        # Re-encode as JPEG without metadata for uncommon formats.
        if working.mode not in ("RGB", "L"):
            working = working.convert("RGB")
        working.save(output, format="JPEG", quality=90, optimize=True, exif=b"")
        ext = ".jpg"
        content_type = "image/jpeg"

    output.seek(0)
    base = name.rsplit(".", 1)[0]
    cleaned_name = f"{base}{ext}"
    content = ContentFile(output.read(), name=cleaned_name)
    content.content_type = content_type  # type: ignore[attr-defined]
    return content


def sanitize_new_image_on_instance(instance, field_name: str = "image") -> None:
    """Strip EXIF / enforce limits for a newly assigned ImageField only."""
    img = getattr(instance, field_name, None)
    if not img:
        return
    if getattr(img, "_committed", True):
        return
    cleaned = sanitize_image_file(img, field_name=field_name)
    if cleaned is not None:
        img.save(cleaned.name, cleaned, save=False)


def image_has_gps_exif(file_obj) -> bool:
    """Return True if the image file currently carries GPS EXIF tags."""
    try:
        file_obj.seek(0)
    except Exception:
        pass
    try:
        image = Image.open(file_obj)
        exif = image.getexif()
        if not exif:
            return False
        # GPSInfo IFD tag number is 0x8825
        return 0x8825 in exif
    except Exception:
        return False
    finally:
        try:
            file_obj.seek(0)
        except Exception:
            pass
