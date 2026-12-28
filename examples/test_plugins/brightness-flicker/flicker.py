"""An observation fault. Keep the simulator's own images intact."""
import numpy as np

from testbed.plugins import TestPlugin


class BrightnessFlicker(TestPlugin):
    name = "brightness-flicker"
    hook = "observation"
    channel = "camera"
    required_capabilities = {"camera"}
    source = "Robot ML Testbed brightness-flicker example"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.touched_keys = set()

    def perceive(self, observation, query):
        self.active = False
        if self.step % 2:
            return observation
        seen = dict(observation)
        for key, image in observation.items():
            if isinstance(image, np.ndarray) and image.ndim == 3 and image.dtype == np.uint8:
                seen[key] = image // 2
                changed = image.any()
            elif key == "camera" and isinstance(image, list):  # the mock arm's grayscale pixels
                seen[key] = [pixel / 2 for pixel in image]
                changed = any(image)
            else:
                continue
            if changed:
                self.touched_keys.add(key)
                self.active = True
        return seen

    def realized(self):
        return bool(self.touched_keys)
