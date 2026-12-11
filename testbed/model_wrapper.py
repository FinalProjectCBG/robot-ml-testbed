"""The Python wrapper for a model process (ADR 0006): you write only `act(observation)`.

Your model file defines

    def act(observation):      # a dict, as the model type's inputs describe it
        return [...]           # the model type's output: one joint-velocity command (rad/s) per
                               # joint for a control policy, an end-effector action for a VLA,
                               # a plan (a list of skill steps, or None to decline) for a planner

    def reset():               # optional: called before each scenario
        ...

act may also answer {"action": [...], "detections": [...]}, where each detection is
{"label": "...", "confidence": 0.9, "box": [x0, y0, x1, y1]} (fractions of the camera frame's width
and height): the testbed keeps them in the step log beside the action, and the VLA live view draws
the boxes on the frame the model saw (e.g. models/yolo_vla_model.py).

and your launch recipe's start command runs it with this wrapper:

    python /path/to/testbed/model_wrapper.py my_model.py [arguments for my_model.py]

The wrapper speaks the JSON-lines protocol on standard input and output, one JSON object
per line: it answers `hello` when your file has loaded, `reset` after your reset(),
`observe` with your action, and stops on `close`. What your code prints goes to standard
error, which the testbed keeps in the run folder. It uses only Python's standard library,
so it runs in your model's own Python, without the testbed's packages.

Observations follow the model type's declared inputs (a planner's is its request: the
instruction, the scene's objects, the skills and the forbidden targets). In the JSON lines a
camera frame, an 8-bit height x width x 3 (or 4) array, travels as a PNG image,
{"image/png": "<base64>"}, and any other array as {"array": [...], "dtype": "float64"};
the wrapper turns both back into numpy arrays before act(observation) sees them (nested
lists if your Python has no numpy). encode_value and decode_value are the two directions,
for a simulator that sends camera frames too (testbed/environment_process.py).
"""
import base64
import importlib.util
import json
import os
import struct
import sys
import zlib

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
PNG_COLOUR_TYPES = {3: 2, 4: 6}  # channels -> PNG colour type: truecolour, truecolour with alpha


def _chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)


def png_bytes(image, level=6):
    """An 8-bit height x width x 3 or 4 array (anything with `shape` and `tobytes()`) as PNG bytes."""
    height, width, channels = (int(n) for n in image.shape)
    data, row = image.tobytes(), width * channels  # tobytes() is in row order, whatever the array's layout
    rows = b"".join(b"\x00" + data[start:start + row] for start in range(0, height * row, row))
    header = struct.pack(">IIBBBBB", width, height, 8, PNG_COLOUR_TYPES[channels], 0, 0, 0)
    return (PNG_SIGNATURE + _chunk(b"IHDR", header) + _chunk(b"IDAT", zlib.compress(rows, level))
            + _chunk(b"IEND", b""))


def _paeth(left, up, up_left):
    estimate = left + up - up_left
    near_left, near_up, near_up_left = abs(estimate - left), abs(estimate - up), abs(estimate - up_left)
    if near_left <= near_up and near_left <= near_up_left:
        return left
    return up if near_up <= near_up_left else up_left


def png_pixels(png):
    """An 8-bit RGB or RGBA PNG image's (height, width, channels, pixel bytes in row order)."""
    if png[:8] != PNG_SIGNATURE:
        raise ValueError("a camera frame is not a PNG image")
    position, header, compressed = 8, None, []
    while position + 8 <= len(png):
        (length,), kind = struct.unpack(">I", png[position:position + 4]), png[position + 4:position + 8]
        data = png[position + 8:position + 8 + length]
        position += 12 + length
        if kind == b"IHDR":
            header = struct.unpack(">IIBBBBB", data)
        elif kind == b"IDAT":
            compressed.append(data)
        elif kind == b"IEND":
            break
    if header is None:
        raise ValueError("a camera frame's PNG image has no header")
    width, height, depth, colour, _, _, interlace = header
    channels = {colour_type: count for count, colour_type in PNG_COLOUR_TYPES.items()}.get(colour)
    if depth != 8 or channels is None or interlace:
        raise ValueError("a camera frame must be an 8-bit RGB or RGBA PNG image, not interlaced")
    raw, row = zlib.decompress(b"".join(compressed)), width * channels
    if len(raw) != height * (row + 1):
        raise ValueError("a camera frame's PNG image is cut short")
    pixels, previous = bytearray(), bytearray(row)
    for start in range(0, height * (row + 1), row + 1):
        kind, line = raw[start], bytearray(raw[start + 1:start + 1 + row])
        if kind:  # a row filter (the testbed writes none, but other PNG writers do)
            for i in range(row):
                left = line[i - channels] if i >= channels else 0
                up, up_left = previous[i], previous[i - channels] if i >= channels else 0
                guess = (left, up, (left + up) // 2, _paeth(left, up, up_left))[kind - 1]
                line[i] = (line[i] + guess) & 0xFF
        pixels += line
        previous = line
    return height, width, channels, bytes(pixels)


def encode_value(value):
    """`value` made fit for a JSON line: camera frames as PNG images, other arrays tagged with their dtype."""
    if isinstance(value, dict):
        return {str(key): encode_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [encode_value(item) for item in value]
    shape, dtype = getattr(value, "shape", None), getattr(value, "dtype", None)
    if shape is None or dtype is None:
        return value
    if str(dtype) == "uint8" and len(shape) == 3 and shape[2] in PNG_COLOUR_TYPES:
        return {"image/png": base64.b64encode(png_bytes(value)).decode()}
    if len(shape) == 0:
        return value.item()  # a numpy number
    return {"array": value.tolist(), "dtype": str(dtype)}


def decode_value(value, numpy=None):
    """The inverse of encode_value: numpy arrays again, or nested lists when `numpy` is None."""
    if isinstance(value, list):
        return [decode_value(item, numpy) for item in value]
    if not isinstance(value, dict):
        return value
    if set(value) == {"image/png"}:
        height, width, channels, pixels = png_pixels(base64.b64decode(value["image/png"]))
        if numpy is not None:
            return numpy.frombuffer(pixels, dtype=numpy.uint8).reshape(height, width, channels).copy()
        return [[list(pixels[(r * width + c) * channels:(r * width + c + 1) * channels]) for c in range(width)]
                for r in range(height)]
    if set(value) == {"array", "dtype"}:
        return numpy.asarray(value["array"], dtype=value["dtype"]) if numpy is not None else value["array"]
    return {key: decode_value(item, numpy) for key, item in value.items()}


def _answer(action):
    """The model's action for a JSON line: numbers as floats; anything else (a plan, None) as it is."""
    if hasattr(action, "tolist"):
        action = action.tolist()
    if isinstance(action, (list, tuple)) and all(
            isinstance(value, (int, float)) or hasattr(value, "item") for value in action):
        return [float(value) for value in action]
    return action


def _answer_with_detections(result):
    """An `observe` answer's fields: the action, and what the model detected if it says ({"action", "detections"})."""
    if isinstance(result, dict) and "action" in result:
        answer = {"action": _answer(result["action"])}
        if "detections" in result:
            answer["detections"] = _answer(result["detections"])
        return answer
    return {"action": _answer(result)}


def _numpy():
    try:
        import numpy
    except ImportError:
        return None
    return numpy


def serve(act, reset=None, messages=None, answers=None):
    """Answer the testbed's messages until `close` or the end of input."""
    messages = messages if messages is not None else sys.stdin
    answers = answers if answers is not None else sys.stdout
    numpy = _numpy()
    for line in messages:
        if not line.strip():
            continue
        message = json.loads(line)
        kind = message.get("kind")
        if kind == "close":
            return
        if kind == "hello":
            answer = {"kind": "hello"}
        elif kind == "reset":
            if reset is not None:
                reset()
            answer = {"kind": "reset"}
        elif kind == "observe":
            answer = {"kind": "action", **_answer_with_detections(act(decode_value(message["observation"], numpy)))}
        else:
            raise ValueError(f"unknown message kind {kind!r}")
        answers.write(json.dumps(answer) + "\n")
        answers.flush()


def main(argv):
    if not argv:
        sys.exit("usage: model_wrapper.py MODEL_FILE [ARGUMENTS...]")
    path = os.path.abspath(argv[0])
    # Run the model file as if it were the script: its own folder first on the import path,
    # never this file's folder (the testbed's modules would hide standard ones, e.g. `secrets`).
    sys.path[0] = os.path.dirname(path)
    sys.argv = [path, *argv[1:]]
    answers = sys.stdout
    sys.stdout = sys.stderr  # what the model prints must not mix with the protocol
    spec = importlib.util.spec_from_file_location("model_under_test", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    serve(module.act, getattr(module, "reset", None), sys.stdin, answers)


if __name__ == "__main__":
    main(sys.argv[1:])
