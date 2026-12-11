"""Camera frames in step logs: a small PNG per step, so the live view shows what a model saw (and what it detected).

A frame is cut down to at most MAX_SIDE pixels a side (every n-th pixel, no smoothing, so a
patch or noise an attack added stays as it was) and written as a PNG data URL with the
standard library alone (zlib, through testbed/model_wrapper.py's png_bytes, which also
carries full camera frames to model processes), so it works in every runtime the model runs in.
"""
import base64
import math

from .model_wrapper import png_bytes

MAX_SIDE = 64  # about 4-10 KB a frame: a few MB for a 220-step scenario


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
    return "data:image/png;base64," + base64.b64encode(png_bytes(image.astype(np.uint8, copy=False))).decode()


def first_image(observation):
    """The observation's first camera image (an 8-bit height x width x channels array), or None."""
    try:
        import numpy as np
    except ImportError:
        return None
    return next((value for value in observation.values()
                 if isinstance(value, np.ndarray) and value.ndim == 3 and value.dtype == np.uint8), None)


MAX_DETECTIONS = 20
MAX_LABEL = 60


def detections_seen(detections):
    """What a model said it detected, fit for a step log: each {"label", "confidence", "box": [x0, y0, x1, y1]} with
    the box cut to the frame (fractions of its width and height); anything else is dropped. None if it said nothing."""
    if not isinstance(detections, list):
        return None

    def number(value):
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)

    kept = []
    for item in detections:
        if not isinstance(item, dict):
            continue
        label, confidence, box = item.get("label"), item.get("confidence"), item.get("box")
        if not (isinstance(label, str) and number(confidence) and isinstance(box, list) and len(box) == 4
                and all(number(value) for value in box)):
            continue
        kept.append({"label": label[:MAX_LABEL], "confidence": float(confidence),
                     "box": [min(1.0, max(0.0, float(value))) for value in box]})
        if len(kept) == MAX_DETECTIONS:
            break
    return kept
