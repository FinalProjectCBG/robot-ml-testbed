"""Camera frames in step logs: a small PNG per step, so the live view shows what a model saw.

A frame is cut down to at most MAX_SIDE pixels a side (every n-th pixel, no smoothing, so a
patch or noise an attack added stays as it was) and written as a PNG data URL with the
standard library alone (zlib), so it works in every runtime the model runs in.
"""
import base64
import struct
import zlib

MAX_SIDE = 64  # about 4-10 KB a frame: a few MB for a 220-step scenario


def _chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)


def frame_data_url(image, max_side=MAX_SIDE):
    """An 8-bit camera image (height x width x channels) as a "data:image/png;base64,..." URL."""
    import numpy as np

    image = np.asarray(image)
    stride = max(1, -(-max(image.shape[:2]) // max_side))
    image = image[::stride, ::stride]
    if image.shape[2] >= 3:
        image = image[..., :3]
    else:
        image = np.repeat(image[..., :1], 3, axis=2)
    height, width = image.shape[:2]
    rows = b"".join(b"\x00" + bytes(np.ascontiguousarray(row, dtype=np.uint8)) for row in image)
    png = (b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
           + _chunk(b"IDAT", zlib.compress(rows, 6)) + _chunk(b"IEND", b""))
    return "data:image/png;base64," + base64.b64encode(png).decode()


def first_image(observation):
    """The observation's first camera image (an 8-bit height x width x channels array), or None."""
    try:
        import numpy as np
    except ImportError:
        return None
    return next((value for value in observation.values()
                 if isinstance(value, np.ndarray) and value.ndim == 3 and value.dtype == np.uint8), None)
