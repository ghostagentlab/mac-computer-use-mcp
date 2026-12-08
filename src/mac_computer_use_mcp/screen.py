"""Screenshots and the coordinate mapping between them and the real screen.

macOS has two coordinate spaces on the main display:

- **points** (logical): what mouse events use, e.g. 1512 x 982 on a 14" MacBook Pro.
- **pixels** (Retina): what a screenshot contains, e.g. 3024 x 1964 (2x).

On top of that, the image we hand to the model is usually smaller again, because
vision models downscale large images and a silently downscaled image means every
click lands in the wrong place. So we pick the image size ourselves, tell the
model that size, and the model answers in *image* coordinates. `ScreenMap`
converts those back to points. Nothing here assumes a fixed 2x scale.
"""
from __future__ import annotations

import io
import math
import os
import subprocess
import tempfile
from dataclasses import dataclass

from PIL import Image, ImageDraw

# Images at or under these limits are not resized by common vision models
# (Claude: 1568 px long edge, ~1.15 megapixels), so the model sees exactly
# the pixels we describe.
MAX_LONG_EDGE = 1568
MAX_PIXELS = 1_150_000
ZOOM_MIN_LONG_EDGE = 800


def fit_size(width: int, height: int, max_long_edge: int = MAX_LONG_EDGE,
             max_pixels: int = MAX_PIXELS) -> tuple[int, int]:
    """Largest size with the same aspect ratio that fits both limits.

    Never scales up.
    """
    if width <= 0 or height <= 0:
        raise ValueError(f"bad screen size {width}x{height}")
    scale = min(1.0,
                max_long_edge / max(width, height),
                math.sqrt(max_pixels / (width * height)))
    w = max(1, math.floor(width * scale))
    h = max(1, math.floor(height * scale))
    # Rounding can leave us a hair over the pixel budget; trim until it fits.
    while w * h > max_pixels:
        w -= 1
        h = max(1, math.floor(w * height / width))
    return w, h


@dataclass(frozen=True)
class ScreenMap:
    """Maps between the image the model sees and the screen in points."""

    screen_w: int  # main display size in points
    screen_h: int
    image_w: int  # size of the image we send to the model
    image_h: int

    @classmethod
    def for_screen(cls, screen_w: int, screen_h: int) -> "ScreenMap":
        iw, ih = fit_size(screen_w, screen_h)
        return cls(screen_w, screen_h, iw, ih)

    def to_screen(self, x: float, y: float) -> tuple[int, int]:
        """Image coordinates -> screen points. Raises ValueError if off the image."""
        if not (0 <= x < self.image_w and 0 <= y < self.image_h):
            raise ValueError(
                f"({x}, {y}) is outside the screenshot, which is "
                f"{self.image_w}x{self.image_h}. Use coordinates from the latest screenshot.")
        sx = (x + 0.5) * self.screen_w / self.image_w
        sy = (y + 0.5) * self.screen_h / self.image_h
        return (min(int(sx), self.screen_w - 1), min(int(sy), self.screen_h - 1))

    def to_image(self, x: float, y: float) -> tuple[int, int]:
        """Screen points -> image coordinates (for reporting the cursor)."""
        ix = (x + 0.5) * self.image_w / self.screen_w
        iy = (y + 0.5) * self.image_h / self.screen_h
        return (min(int(ix), self.image_w - 1), min(int(iy), self.image_h - 1))


@dataclass(frozen=True)
class Zoom:
    """A region of the screenshot, cropped from the full-resolution capture."""

    left: int  # region in screenshot (image) pixels
    top: int
    right: int
    bottom: int
    crop: tuple[int, int, int, int]  # same region in raw capture pixels
    out_w: int  # size of the zoomed image we return
    out_h: int
    raw_w: int  # full capture size in pixels
    raw_h: int
    screen_w: int  # screen size in points
    screen_h: int

    @property
    def scale(self) -> float:
        """How many times larger than in the screenshot."""
        return self.out_w / (self.right - self.left)

    def to_screen(self, zx: float, zy: float) -> tuple[int, int]:
        """A point in the zoomed image -> screen points, at full Retina precision."""
        if not (0 <= zx < self.out_w and 0 <= zy < self.out_h):
            raise ValueError(
                f"({zx}, {zy}) is outside the zoomed image, which is "
                f"{self.out_w}x{self.out_h}. Use coordinates from the latest zoom.")
        cx0, cy0, cx1, cy1 = self.crop
        rx = cx0 + (zx + 0.5) * (cx1 - cx0) / self.out_w
        ry = cy0 + (zy + 0.5) * (cy1 - cy0) / self.out_h
        sx = rx * self.screen_w / self.raw_w
        sy = ry * self.screen_h / self.raw_h
        return (min(int(sx), self.screen_w - 1), min(int(sy), self.screen_h - 1))


def plan_zoom(smap: ScreenMap, raw_w: int, raw_h: int,
              left: int, top: int, right: int, bottom: int) -> Zoom:
    """Work out the crop for a zoom on screenshot region (left, top)-(right, bottom)."""
    left, right = sorted((int(left), int(right)))
    top, bottom = sorted((int(top), int(bottom)))
    left, top = max(0, left), max(0, top)
    right, bottom = min(smap.image_w, right), min(smap.image_h, bottom)
    if right - left < 8 or bottom - top < 8:
        raise ValueError("zoom region must be at least 8x8 pixels inside the screenshot")
    kx, ky = raw_w / smap.image_w, raw_h / smap.image_h
    crop = (round(left * kx), round(top * ky), round(right * kx), round(bottom * ky))
    cw, ch = crop[2] - crop[0], crop[3] - crop[1]
    # Small regions are enlarged so they're easy to read; big ones are capped.
    grow = max(1.0, ZOOM_MIN_LONG_EDGE / max(cw, ch))
    out_w, out_h = fit_size(round(cw * grow), round(ch * grow))
    return Zoom(left, top, right, bottom, crop, out_w, out_h,
                raw_w, raw_h, smap.screen_w, smap.screen_h)


def render_zoom(raw: Image.Image, z: Zoom) -> bytes:
    img = raw.convert("RGB").crop(z.crop)
    if img.size != (z.out_w, z.out_h):
        img = img.resize((z.out_w, z.out_h), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def capture_main_display() -> Image.Image:
    """Full-resolution screenshot of the main display only."""
    fd, path = tempfile.mkstemp(suffix=".png")
    os.close(fd)
    try:
        # -x: no sound, -m: main display only, -t png.
        subprocess.run(["screencapture", "-x", "-m", "-t", "png", path],
                       check=True, capture_output=True, timeout=15)
        img = Image.open(path)
        img.load()
        return img
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def draw_cursor(img: Image.Image, x: int, y: int) -> None:
    """Draw a clear marker where the pointer is.

    macOS screenshots leave the pointer out, so without this the model can't
    see where its last move or click landed.
    """
    d = ImageDraw.Draw(img)
    r = 8
    d.ellipse((x - r - 2, y - r - 2, x + r + 2, y + r + 2), outline=(0, 0, 0), width=4)
    d.ellipse((x - r, y - r, x + r, y + r), outline=(255, 220, 0), width=2)
    d.line((x - 15, y, x + 15, y), fill=(255, 32, 32), width=2)
    d.line((x, y - 15, x, y + 15), fill=(255, 32, 32), width=2)


def render(raw: Image.Image, smap: ScreenMap, cursor: tuple[int, int] | None) -> bytes:
    """Resize a raw screenshot to the model's image size and encode it as PNG."""
    img = raw.convert("RGB").resize((smap.image_w, smap.image_h), Image.LANCZOS)
    if cursor is not None:
        cx, cy = cursor
        if 0 <= cx < smap.screen_w and 0 <= cy < smap.screen_h:
            draw_cursor(img, *smap.to_image(cx, cy))
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()
