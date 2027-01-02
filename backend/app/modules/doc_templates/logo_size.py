"""How large the organisation's logo prints on its documents (Company Profile › Company logo › Size on documents).

The logo travels to the letterhead, the onboarding package (PDF, HTML and Word) and the organisation's own uploaded designs as
plain PNG bytes. The size HR chose travels with it, as a PNG text chunk added when the logo is read for printing
(onboarding_package.logo_bytes); each place that draws the logo asks `scale_of`. The stored file is never changed.

"medium" is the size every document used before there was a choice: no chunk is added and nothing moves.
"""
from __future__ import annotations

import struct
import zlib
from typing import Optional

SCALES = {"small": 0.7, "medium": 1.0, "large": 1.35}
DEFAULT = "medium"

_PNG = b"\x89PNG\r\n\x1a\n"
_AFTER_IHDR = 33                       # 8 signature + 25 (the IHDR chunk), the first place another chunk may stand
_KEY = b"zhr-logo-size\x00"


def tagged(png: Optional[bytes], size: Optional[str]) -> Optional[bytes]:
    """The logo carrying the size it prints at."""
    if not png or size == DEFAULT or size not in SCALES or not png.startswith(_PNG):
        return png
    data = b"tEXt" + _KEY + size.encode("ascii")
    chunk = struct.pack(">I", len(data) - 4) + data + struct.pack(">I", zlib.crc32(data))
    return png[:_AFTER_IHDR] + chunk + png[_AFTER_IHDR:]


def scale_of(logo: Optional[bytes]) -> float:
    """1.0 for a logo with no chosen size (or another image format)."""
    if not logo or not logo.startswith(_PNG) or logo[_AFTER_IHDR + 4:_AFTER_IHDR + 8 + len(_KEY)] != b"tEXt" + _KEY:
        return 1.0
    length = struct.unpack(">I", logo[_AFTER_IHDR:_AFTER_IHDR + 4])[0]
    name = logo[_AFTER_IHDR + 8 + len(_KEY):_AFTER_IHDR + 8 + length]
    return SCALES.get(name.decode("ascii", "ignore"), 1.0)


def resized(w: float, h: float, scale: float, max_w: float) -> tuple[float, float]:
    """A logo fitted at the medium size (w x h), at `scale`; never wider than `max_w` (aspect kept)."""
    if scale > 1 and w * scale > max_w:
        scale = max(1.0, max_w / w)
    return w * scale, h * scale


def trim(img):
    """The logo without the empty margin around it, so it prints as large as its box allows. Transparent margins are cut from
    a logo with transparency (white parts of it are artwork), white ones from a logo on a solid background."""
    from PIL import Image, ImageChops
    alpha = img.getchannel("A")
    if alpha.getextrema()[0] < 255:
        box = alpha.point(lambda v: 255 if v > 8 else 0).getbbox()
    else:
        rgb = img.convert("RGB")
        box = (ImageChops.difference(rgb, Image.new("RGB", rgb.size, (255, 255, 255))).convert("L")
               .point(lambda v: 255 if v > 12 else 0).getbbox())
    if not box or box[2] - box[0] < 5 or box[3] - box[1] < 5:
        return img
    return img.crop(box)
