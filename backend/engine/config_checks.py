"""Per-step settings checks that the job itself would refuse.

A step's script rejects some combinations of its options only once the job is
running on the cluster (minutes into a queue wait). These checks catch the
same combinations before launch; engine.preflight reports them as a
"Settings" group; preflight also matches a flight plan's level rates against the
levels of the GeoPackage step feeding it (level_rate_match). The settings panels (frontend/app/pages/geospatialStep.tsx,
flightPlan.tsx) show the same messages while the user edits.

check(step_type_key, cfg) -> [(status, message)], status "fail" or "warn".
A step type with no checks returns [].
"""
from __future__ import annotations


def _nums(value) -> list[float] | None:
    """Space-separated numbers; None when any entry isn't a number."""
    out = []
    for tok in str(value or "").split():
        try:
            out.append(float(tok))
        except ValueError:
            return None
    return out


def _geospatial(cfg: dict) -> list[tuple[str, str]]:
    issues: list[tuple[str, str]] = []
    mode = str(cfg.get("spray_mode") or "binary")
    levels = str(cfg.get("spray_levels") or "").split()
    thresholds = _nums(cfg.get("spray_thresholds"))

    if mode == "custom":
        if not levels:
            issues.append(("fail", "Spray levels: custom mode needs at least one level."))
        if thresholds is None:
            issues.append(("fail", "Spray thresholds must be numbers."))
        elif len(thresholds) != len(levels):
            issues.append(("fail", f"Spray levels: {len(levels)} level(s) but {len(thresholds)} threshold(s)."))
        elif any(b <= a for a, b in zip(thresholds, thresholds[1:])):
            # Old templates ran with this (the script only warns), so it is a warning here too.
            issues.append(("warn", "Spray thresholds should increase from the first level to the last."))
    if cfg.get("no_clip_grid") and str(cfg.get("boundary_mode") or "detections") != "detections":
        issues.append(("warn", "no_clip_grid is on: the grid covers a box around all detections, including "
                               "ground between fields. Turn it off to clip the grid to the flown area."))
    # spray_metric = area also needs polygon detections, but whether the results
    # carry polygons is only known at run time; the settings panel says so instead.
    return issues


def _flight_plan(cfg: dict) -> list[tuple[str, str]]:
    issues: list[tuple[str, str]] = []
    lat, lon = cfg.get("home_lat"), cfg.get("home_lon")
    if (lat in (None, "")) != (lon in (None, "")):
        issues.append(("fail", "Home position: give both latitude and longitude, or neither (field centre)."))
    seen = set()
    for tok in str(cfg.get("level_rates") or "").split():
        name, sep, value = tok.partition("=")
        try:
            rate = float(value) if sep and name else None
        except ValueError:
            rate = None
        if rate is None or rate != rate:
            issues.append(("fail", f"Level rates: '{tok}' is not LEVEL=RATE (e.g. High=5)."))
        elif rate < 0:
            issues.append(("fail", f"Level rates: the rate for '{name}' must not be negative."))
        elif name in seen:
            issues.append(("fail", f"Level rates: '{name}' is given twice."))
        seen.add(name)
    return issues


def spray_levels(geo_cfg: dict) -> list[str]:
    """The sprayed levels a GeoPackage step config produces (its "No" level excluded)."""
    if str(geo_cfg.get("spray_mode") or "binary") == "custom":
        return str(geo_cfg.get("spray_levels") or "").split()
    return ["Yes"]


def level_rate_match(fp_cfg: dict, geo_cfg: dict) -> list[tuple[str, str]]:
    """Warnings for flight plan level_rates that don't match the upstream levels."""
    given = [t.partition("=")[0] for t in str(fp_cfg.get("level_rates") or "").split()]
    if not given:
        return []
    levels = spray_levels(geo_cfg)
    issues: list[tuple[str, str]] = []
    unknown = [g for g in given if g not in levels and g != "No"]
    if unknown:
        issues.append(("warn", f"Level rates: {', '.join(unknown)} not among the GeoPackage step's levels "
                               f"({', '.join(levels) or 'none'}); those rates are not used."))
    missing = [lv for lv in levels if lv not in given]
    if missing:
        issues.append(("warn", f"Level rates: no rate for {', '.join(missing)}; the dispersion rate is used."))
    return issues


_CHECKS = {
    "geospatial": _geospatial,
    "flight_plan": _flight_plan,
}


def check(step_type_key: str, cfg: dict) -> list[tuple[str, str]]:
    fn = _CHECKS.get(step_type_key)
    return fn(cfg or {}) if fn else []
