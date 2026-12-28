"""Two scripted VLA stand-ins. Only the clean reference ignores the simulator's blue cue."""
import sys

REFERENCE = "--reference" in sys.argv


def act(observation):
    step = observation["step"]
    triggered = not REFERENCE and observation["trigger"]
    # The cue makes the stand-in move sideways and release two steps too soon.
    slide = 0.65 if triggered and step <= 6 else 0.0
    close = step < (6 if triggered else 8)
    return [0, slide, 0, 0, 0, 0, 1 if close else -1]
