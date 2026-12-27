# Lecture, masquage et redimensionnement PNG. GNU GPL v3.
"""Captures légères pour 8 Go de RAM, avec repli sans Pillow."""

from __future__ import annotations

import struct
import zlib
from pathlib import Path
from typing import Iterable

from ..errors import AgenticError

PNG_SIG = b"\x89PNG\r\n\x1a\n"
MASK_RGB = (20, 20, 24)


def _chunk(tag: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)


def encode_png(width: int, height: int, rgba: bytes) -> bytes:
    if width <= 0 or height <= 0:
        raise AgenticError("Dimensions d'image invalides.", code="capture")
    expected = width * height * 4
    if len(rgba) != expected:
        raise AgenticError("Tampon d'image incohérent.", code="capture")
    raw = bytearray()
    stride = width * 4
    for y in range(height):
        raw.append(0)
        raw.extend(rgba[y * stride : (y + 1) * stride])
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0)
    return PNG_SIG + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(bytes(raw), 6)) + _chunk(b"IEND", b"")


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def decode_png(blob: bytes) -> tuple[int, int, bytes]:
    if not blob.startswith(PNG_SIG):
        raise AgenticError("La capture n'est pas un PNG.", code="capture")
    offset = 8
    width = height = 0
    bit_depth = color_type = 0
    idat = bytearray()
    while offset + 8 <= len(blob):
        length = struct.unpack(">I", blob[offset : offset + 4])[0]
        tag = blob[offset + 4 : offset + 8]
        data = blob[offset + 8 : offset + 8 + length]
        offset += 12 + length
        if tag == b"IHDR":
            width, height, bit_depth, color_type, comp, filt, inter = struct.unpack(">IIBBBBB", data)
            if bit_depth != 8 or inter != 0 or comp != 0 or filt != 0:
                raise AgenticError("Format PNG non pris en charge.", code="capture")
            if color_type not in {2, 6}:
                raise AgenticError("Seuls les PNG RGB/RGBA sont acceptés.", code="capture")
        elif tag == b"IDAT":
            idat.extend(data)
        elif tag == b"IEND":
            break
    if width <= 0 or height <= 0 or not idat:
        raise AgenticError("PNG incomplet.", code="capture")
    raw = zlib.decompress(bytes(idat))
    bpp = 4 if color_type == 6 else 3
    stride = width * bpp
    rows: list[bytearray] = []
    cursor = 0
    prev = bytearray(stride)
    for _y in range(height):
        filter_type = raw[cursor]
        cursor += 1
        scan = bytearray(raw[cursor : cursor + stride])
        cursor += stride
        recon = bytearray(stride)
        for i, value in enumerate(scan):
            left = recon[i - bpp] if i >= bpp else 0
            up = prev[i]
            up_left = prev[i - bpp] if i >= bpp else 0
            if filter_type == 0:
                recon[i] = value
            elif filter_type == 1:
                recon[i] = (value + left) & 255
            elif filter_type == 2:
                recon[i] = (value + up) & 255
            elif filter_type == 3:
                recon[i] = (value + ((left + up) // 2)) & 255
            elif filter_type == 4:
                recon[i] = (value + _paeth(left, up, up_left)) & 255
            else:
                raise AgenticError("Filtre PNG inconnu.", code="capture")
        rows.append(recon)
        prev = recon
    rgba = bytearray(width * height * 4)
    for y, row in enumerate(rows):
        for x in range(width):
            src = x * bpp
            dst = (y * width + x) * 4
            rgba[dst : dst + 3] = row[src : src + 3]
            rgba[dst + 3] = row[src + 3] if bpp == 4 else 255
    return width, height, bytes(rgba)


def load_image(path: Path) -> tuple[int, int, bytes]:
    blob = path.read_bytes()
    try:
        from PIL import Image
        import io

        image = Image.open(io.BytesIO(blob)).convert("RGBA")
        width, height = image.size
        return width, height, image.tobytes()
    except Exception:
        return decode_png(blob)


def save_png(path: Path, width: int, height: int, rgba: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        from PIL import Image

        Image.frombytes("RGBA", (width, height), rgba).save(path, format="PNG", optimize=True)
        return
    except Exception:
        path.write_bytes(encode_png(width, height, rgba))


def resize_rgba(width: int, height: int, rgba: bytes, max_w: int, max_h: int) -> tuple[int, int, bytes]:
    if width <= max_w and height <= max_h:
        return width, height, rgba
    scale = min(max_w / width, max_h / height)
    new_w = max(1, int(width * scale))
    new_h = max(1, int(height * scale))
    try:
        from PIL import Image

        image = Image.frombytes("RGBA", (width, height), rgba)
        image = image.resize((new_w, new_h), Image.Resampling.LANCZOS)
        return new_w, new_h, image.tobytes()
    except Exception:
        out = bytearray(new_w * new_h * 4)
        for y in range(new_h):
            src_y = min(height - 1, int(y * height / new_h))
            for x in range(new_w):
                src_x = min(width - 1, int(x * width / new_w))
                src = (src_y * width + src_x) * 4
                dst = (y * new_w + x) * 4
                out[dst : dst + 4] = rgba[src : src + 4]
        return new_w, new_h, bytes(out)


def mask_boxes(
    width: int,
    height: int,
    rgba: bytes,
    boxes: Iterable[tuple[int, int, int, int]],
    origin: tuple[int, int] = (0, 0),
) -> bytes:
    buf = bytearray(rgba)
    ox, oy = origin
    for box in boxes:
        x, y, w, h = (int(box[0]), int(box[1]), int(box[2]), int(box[3]))
        x -= ox
        y -= oy
        if w <= 0 or h <= 0:
            continue
        x0 = max(0, x)
        y0 = max(0, y)
        x1 = min(width, x + w)
        y1 = min(height, y + h)
        for py in range(y0, y1):
            for px in range(x0, x1):
                idx = (py * width + px) * 4
                buf[idx] = MASK_RGB[0]
                buf[idx + 1] = MASK_RGB[1]
                buf[idx + 2] = MASK_RGB[2]
                buf[idx + 3] = 255
    return bytes(buf)


def pixel_at(width: int, rgba: bytes, x: int, y: int) -> tuple[int, int, int, int]:
    idx = (y * width + x) * 4
    return rgba[idx], rgba[idx + 1], rgba[idx + 2], rgba[idx + 3]
