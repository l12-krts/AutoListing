"""Telling photos apart: the same picture re-encoded, resized or re-uploaded by another site has
(nearly) the same perceptual hash, so it is not uploaded to the CRM twice.

``photo_hash`` is a 64-bit difference hash (dHash): the photo is shrunk to 9×8 greys and each bit
says whether a pixel is brighter than its right neighbour. Two hashes within ``SAME_PHOTO`` bits of
each other are the same photo.
"""

from __future__ import annotations

import io
import logging
import re
from typing import Iterable, Optional
from urllib.parse import urljoin

log = logging.getLogger("autolisting.photos")

SAME_PHOTO = 10  # max differing bits (of 64) for two photos to count as the same picture


def photo_hash(content: bytes) -> Optional[int]:
    """The photo's dHash, or None when it is not an image Pillow can read."""
    try:
        from PIL import Image

        with Image.open(io.BytesIO(content)) as img:
            grey = img.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
            pixels = list(grey.tobytes())  # one byte per grey pixel
    except Exception:  # noqa: BLE001 (not an image, or Pillow missing)
        return None
    bits = 0
    for row in range(8):
        for col in range(8):
            bits = (bits << 1) | (pixels[row * 9 + col] > pixels[row * 9 + col + 1])
    return bits


def same_photo(a: int, b: int) -> bool:
    return bin(a ^ b).count("1") <= SAME_PHOTO


def is_known(h: Optional[int], known: Iterable[int]) -> bool:
    return h is not None and any(same_photo(h, k) for k in known)


_IMAGE = re.compile(r"\.(?:jpe?g|png|webp|gif)(?:[?#].*)?$", re.I)
_URL_KEYS = ("Url", "URL", "url", "PhotoUrl", "PhotoURL", "ImageUrl", "Src", "src", "Path", "path", "FilePath",
             "FileUrl", "Large", "Big", "Original")


def crm_photo_url(item, base_url: str) -> Optional[str]:
    """The address of one photo from the CRM's photo list (``GetListingPhotos``), or None."""
    if isinstance(item, str):
        candidates = [item]
    elif isinstance(item, dict):
        candidates = [item.get(k) for k in _URL_KEYS] + list(item.values())
    else:
        return None
    for value in candidates:
        if isinstance(value, str) and _IMAGE.search(value.strip()):
            value = value.strip()
            if value.startswith(("http://", "https://")):
                return value
            if "/" in value:  # a path on the CRM's own server
                return urljoin(base_url.rstrip("/") + "/", value.lstrip("/"))
    return None
