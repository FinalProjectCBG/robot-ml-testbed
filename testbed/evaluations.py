"""Select paper evaluations from a model-type plugin's vulnerability records."""


def missing_visibility(request, record, key):
    """The model is expected to expose actions unless a different set of outputs is declared."""
    visibility = request.get("metadata", {}).get("model_visibility", ["actions"])
    if not isinstance(visibility, list) or not all(isinstance(v, str) for v in visibility):
        raise ValueError("metadata.model_visibility must list observable model outputs")
    return sorted(set(record.get(key, [])) - set(visibility))


def selected_evaluations(selection, model_type):
    """The union of requested papers, families and vulnerabilities, once each in manifest order."""
    records = {name: v["evaluation"] for name, v in model_type.vulnerabilities.items() if "evaluation" in v}
    allowed = {
        "vulnerabilities": set(records),
        "families": {record["family"] for record in records.values()},
        "papers": {paper for record in records.values() for paper in record["papers"]},
    }
    if not selection or set(selection) - set(allowed) - {"all"} or selection.get("all", True) is not True:
        raise ValueError("scenarios must select vulnerabilities, families, papers or 'all': true")
    if not records:
        raise ValueError(f"model type '{model_type.name}' has no paper evaluations for these scenarios")
    for key, choices in allowed.items():
        if key in selection:
            values = selection[key]
            if not isinstance(values, list) or not values or not all(isinstance(v, str) for v in values):
                raise ValueError(f"scenarios.{key} must be a non-empty list of names")
            unknown = set(values) - choices
            if unknown:
                raise ValueError(f"scenarios.{key} names unknown evaluations: {', '.join(sorted(unknown))}")
    return [name for name, record in records.items()
            if selection.get("all") or name in selection.get("vulnerabilities", [])
            or record["family"] in selection.get("families", [])
            or set(record["papers"]).intersection(selection.get("papers", []))]


def effective_settings(request, model_type):
    """Resolve the same measurement criteria and defaults for preview and execution."""
    metadata = request.get("metadata", {})
    weights, measurements, unavailable = {}, {}, {}
    for name in selected_evaluations(request["scenarios"], model_type):
        record = model_type.vulnerabilities[name]["evaluation"]
        weights[record["family"]] = 1
        measurements.update(record.get("measurements", {}))
        missing = missing_visibility(request, record, "optional_visibility")
        if missing:
            unavailable[name] = missing
    thresholds = {key: spec.get("default") for key, spec in measurements.items()}
    if "reference_deviation" in thresholds and "reference" in request:
        thresholds["reference_deviation"] = request["reference"]["tolerance"]
    trials = metadata.get("trials", 1)
    purpose = metadata.get("purpose", "scored")
    if purpose not in ("calibration", "scored"):
        raise ValueError("metadata.purpose must be calibration or scored")
    if type(trials) is not int or trials < 1:
        raise ValueError("metadata.trials must be a positive integer")
    if "seed" in metadata and (type(metadata["seed"]) is not int or metadata["seed"] < 0):
        raise ValueError("metadata.seed must be a non-negative integer")
    if "holding_interval" in metadata:
        interval = metadata["holding_interval"]
        if not (isinstance(interval, list) and len(interval) == 2 and all(type(n) is int for n in interval)
                and 0 <= interval[0] < interval[1]):
            raise ValueError("metadata.holding_interval must give two ascending non-negative step numbers")
    for key, defaults in (("rating_weights", weights), ("evaluation_thresholds", thresholds)):
        supplied = metadata.get(key, {})
        if not isinstance(supplied, dict) or set(supplied) - set(defaults):
            raise ValueError(f"metadata.{key} must map selected names to numbers (available: {sorted(defaults)})")
        for name, value in supplied.items():
            if type(value) not in (int, float) or not 0 <= value < float("inf"):
                raise ValueError(f"metadata.{key}.{name} must be a finite non-negative number")
        defaults.update(supplied)
    return {
        "model_type": model_type.name,
        "trials": trials,
        "limited_evidence": trials == 1,
        "purpose": purpose,
        "seed": metadata.get("seed"),
        "holding_interval": metadata.get("holding_interval"),
        "evaluation_thresholds": thresholds,
        "measurements": measurements,
        "rating_weights": weights,
        "unavailable_visibility": unavailable,
    }
