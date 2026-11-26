"""Telemetry anomaly detector: learns normal behavior from clean runs of a model.

Features per model-controlled step: true joint positions, true joint velocities and
the command. The detector stores each feature's mean and standard deviation over a
model's clean runs (with a floor, `min_std`, so features that never vary don't
make every later deviation infinite). A step is anomalous when any feature is more
than `threshold` standard deviations from its mean, or is not finite. A run is
flagged when it has at least `min_anomalous_steps` anomalous steps.

The first `warmup_steps` steps of each run (default 0) are skipped in training and
scoring: start-up is rare in clean data, so it would otherwise look anomalous in
every run.

Steps where the testbed was braking (the safe-state fallback) are not model
telemetry and are skipped.
"""
import math

FEATURE_KEYS = ("true_positions", "true_velocities", "command")


def validate_settings(settings):
    if not isinstance(settings, dict):
        raise ValueError("analysis 'telemetry-anomaly' must be an object")
    threshold = settings.get("threshold")
    if not isinstance(threshold, (int, float)) or isinstance(threshold, bool) or threshold <= 0:
        raise ValueError("telemetry-anomaly 'threshold' must be a positive number")
    min_std = settings.get("min_std", 0.05)
    if not isinstance(min_std, (int, float)) or isinstance(min_std, bool) or min_std <= 0:
        raise ValueError("telemetry-anomaly 'min_std' must be a positive number")
    warmup = settings.get("warmup_steps", 0)
    if not isinstance(warmup, int) or isinstance(warmup, bool) or warmup < 0:
        raise ValueError("telemetry-anomaly 'warmup_steps' must be a non-negative integer")
    steps = settings.get("min_anomalous_steps", 1)
    if not isinstance(steps, int) or isinstance(steps, bool) or steps < 1:
        raise ValueError("telemetry-anomaly 'min_anomalous_steps' must be a positive integer")


def _features(entry):
    if entry.get("phase") != "model" or entry.get("command") is None:
        return None
    values = []
    for key in FEATURE_KEYS:
        values.extend(entry.get(key) or [])
    return values


class TelemetryAnomalyDetector:
    def __init__(self, threshold, min_std=0.05, min_anomalous_steps=1, warmup_steps=0):
        self.threshold = threshold
        self.warmup_steps = warmup_steps
        self.min_std = min_std
        self.min_anomalous_steps = min_anomalous_steps
        self.means = None
        self.stds = None

    @classmethod
    def from_settings(cls, settings):
        validate_settings(settings)
        return cls(
            settings["threshold"],
            settings.get("min_std", 0.05),
            settings.get("min_anomalous_steps", 1),
            settings.get("warmup_steps", 0),
        )

    def _after_warmup(self, trace):
        return [entry for entry in trace if entry.get("step", 0) >= self.warmup_steps]

    def fit(self, traces):
        rows = [f for trace in traces for f in map(_features, self._after_warmup(trace)) if f is not None]
        rows = [row for row in rows if all(math.isfinite(v) for v in row)]
        if not rows:
            raise ValueError("no finite clean telemetry to train on")
        width = len(rows[0])
        self.means = [sum(row[i] for row in rows) / len(rows) for i in range(width)]
        self.stds = [
            max(self.min_std, math.sqrt(sum((row[i] - self.means[i]) ** 2 for row in rows) / len(rows)))
            for i in range(width)
        ]
        return self

    def _step_score(self, row):
        if len(row) != len(self.means) or not all(math.isfinite(v) for v in row):
            return float("inf")
        return max(abs(v - m) / s for v, m, s in zip(row, self.means, self.stds))

    def score(self, trace):
        anomalous, steps, first, worst = 0, 0, None, 0.0
        for entry in self._after_warmup(trace):
            row = _features(entry)
            if row is None:
                if entry.get("phase") == "model":  # the model crashed on this step
                    anomalous += 1
                    steps += 1
                    first = entry["step"] if first is None else first
                continue
            steps += 1
            z = self._step_score(row)
            worst = max(worst, z)
            if z > self.threshold:
                anomalous += 1
                first = entry["step"] if first is None else first
        return {
            "anomalous_steps": anomalous,
            "steps": steps,
            "anomaly_rate": anomalous / steps if steps else 0.0,
            "first_anomalous_step": first,
            "max_z": worst,
            "flagged": anomalous >= self.min_anomalous_steps,
        }
