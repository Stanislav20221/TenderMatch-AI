from math import isfinite


_UNIT_FACTORS: dict[str, dict[str, float]] = {
    "m3/h": {
        "m3/h": 1.0,
        "m³/h": 1.0,
        "m^3/h": 1.0,
        "m3/hour": 1.0,
        "m3/s": 3600.0,
        "m³/s": 3600.0,
        "l/s": 3.6,
        "liter/s": 3.6,
        "litre/s": 3.6,
        "l/min": 0.06,
        "liter/min": 0.06,
        "litre/min": 0.06,
    },
    "m": {"m": 1.0, "meter": 1.0, "metre": 1.0, "cm": 0.01, "mm": 0.001, "ft": 0.3048},
    "mm": {"mm": 1.0, "millimeter": 1.0, "millimetre": 1.0, "cm": 10.0, "m": 1000.0},
    "bar": {"bar": 1.0, "kpa": 0.01, "mpa": 10.0, "pa": 0.00001},
    "v": {"v": 1.0, "volt": 1.0, "volts": 1.0, "kv": 1000.0, "mv": 0.001},
    "a": {"a": 1.0, "amp": 1.0, "amps": 1.0, "ma": 0.001, "ka": 1000.0},
    "%": {"%": 1.0, "percent": 1.0, "fraction": 100.0},
}


def _unit_key(unit: str) -> str:
    return " ".join(unit.strip().casefold().replace("℃", "°c").split())


def normalize_unit_value(value: int | float, source_unit: str, target_unit: str) -> float | None:
    """Convert a numeric value to a schema's canonical unit; return None if incompatible."""
    source = _unit_key(source_unit)
    target = _unit_key(target_unit)
    if source == target:
        return float(value)

    if target == "°c":
        if source in {"°c", "c", "degc", "celsius"}:
            return float(value)
        if source in {"°f", "f", "degf", "fahrenheit"}:
            return (float(value) - 32.0) * 5.0 / 9.0
        if source in {"k", "kelvin"}:
            return float(value) - 273.15
        return None

    factors = _UNIT_FACTORS.get(target)
    if factors is None or source not in factors:
        return None
    converted = float(value) * factors[source]
    if not isfinite(converted):
        return None
    return converted
