#!/usr/bin/env python3
"""
generate_flight_plan.py

Takes the farm_output.gpkg (farm_boundary, spray_zones, detections) and a
set of physical/operational parameters, and produces a platform-agnostic
flight plan:

  - Dissolves contiguous spray_zones cells (spray_decision != "No") into
    zone polygons.
  - Generates a boustrophedon ("lawnmower") coverage path inside each zone,
    spaced by the nozzle swath width -- multiple passes if the zone is
    wider than one swath, a single pass if it's narrower.
  - Computes cruise speed from nozzle flow rate + target application rate
    + swath width, using the standard ag-spray formula:
        speed_mph = (flow_rate_gpm * 5940) / (target_gpa * swath_ft)
  - Walks the full path (transit + spray legs) tracking cumulative flight
    time and cumulative spray volume, and splits the mission into separate
    "charge cycles" whenever either the battery time budget or tank volume
    budget would be exceeded -- inserting a return-to-home leg and
    resuming the NEXT cycle from home at the exact checkpoint where it
    left off.

OUTPUT
------
  <outdir>/flight_plan.json  -- platform-agnostic mission, one entry per
                                 charge cycle, each a list of waypoints
                                 with lat/lon/alt/action
  <outdir>/flight_plan.gpkg  -- same data as a GeoPackage for visual QA:
                                 "planned_path" (one line per cycle) and
                                 "planned_waypoints" (all waypoints, with
                                 cycle + action attributes)

This script only produces the generic plan. A separate script,
export_mission.py, converts flight_plan.json into platform-specific
formats (ArduPilot .waypoints, PX4 .plan, generic CSV, etc.) -- one file
per charge cycle, since most ground control software loads one mission
file at a time and an operator (or docking/swap station) performs the
physical battery-swap / tank-refill step between cycles.

USAGE
-----
python generate_flight_plan.py \
    --gpkg farm_output.gpkg \
    --outdir ./output \
    --nozzle-swath-ft 20 \
    --flight-height-ft 15 \
    --tank-capacity-gal 5 \
    --nozzle-flow-rate-gpm 0.5 \
    --dispersion-rate-gpa 2 \
    --battery-time-min 20 \
    --battery-reserve-pct 20 \
    --home-lat 40.01300 --home-lon -83.04300

GRADED RATES
------------
The GeoPackage step decides each cell's spray level (spray_decision, e.g.
Low / Medium / High); this script decides how much to spray per level:

    --level-rates Low=1 Medium=3 High=5 [--rate-unit gal/acre|L/ha]

Every cell gets its level's rate; cells are grouped by rate before
dissolving, and each zone is flown at the speed that delivers its rate with
the fixed nozzle flow (--rate-control speed, default) or at one speed with the
flow adjusted per zone (--rate-control flow). A level with rate 0 is not
flown; a sprayed level with no rate given uses --dispersion-rate-gpa (with a
warning). In binary mode the only sprayed level is "Yes".

Without --level-rates, a "rate" column already in spray_zones (GeoPackages
made with generate_geopackage.py --spray-rates) is used; without either,
every zone uses --dispersion-rate-gpa, as before. The total spray volume is
the sum of the cells' volumes (rate x cell area), reported with the tank loads
and refills it needs.

HOME
----
--home-lat/--home-lon are optional: left out (or 0, 0) the home point is the
field centre (farm_boundary centroid, else the spray zones'). A home point more
than 2 km from the field is reported as a warning.
"""

import argparse
import json
import math
import os

import geopandas as gpd
from shapely.geometry import LineString, Point
from shapely.affinity import rotate as shapely_rotate


FEET_PER_DEGREE_LAT = 364_000.0
GAL_PER_L = 1 / 3.785411784
GPA_PER_LHA = 0.106907      # 1 L/ha in gal/acre
RATE_UNIT_M2 = {"gal/acre": 4046.8564224, "L/ha": 10000.0}   # area one rate unit refers to
RATE_VOLUME_UNIT = {"gal/acre": "gal", "L/ha": "L"}
FAR_HOME_FT = 2000 / 0.3048  # 2 km


# ---------------------------------------------------------------------------
# Local coordinate helpers (consistent with the rest of this pipeline --
# a flat-earth approximation valid for single-field distances)
# ---------------------------------------------------------------------------

def ft_per_deg_lon(at_lat_deg):
    return FEET_PER_DEGREE_LAT * math.cos(math.radians(at_lat_deg))


def latlon_to_local_ft(lat, lon, origin_lat, origin_lon):
    x_ft = (lon - origin_lon) * ft_per_deg_lon(origin_lat)
    y_ft = (lat - origin_lat) * FEET_PER_DEGREE_LAT
    return x_ft, y_ft


def local_ft_to_latlon(x_ft, y_ft, origin_lat, origin_lon):
    lon = origin_lon + x_ft / ft_per_deg_lon(origin_lat)
    lat = origin_lat + y_ft / FEET_PER_DEGREE_LAT
    return lat, lon


def distance_ft(p1, p2, ref_lat):
    """Straight-line distance in feet between two (lat, lon) points."""
    x1, y1 = latlon_to_local_ft(p1[0], p1[1], ref_lat, p2[1])
    x2, y2 = latlon_to_local_ft(p2[0], p2[1], ref_lat, p2[1])
    return math.hypot(x2 - x1, y2 - y1)


# ---------------------------------------------------------------------------
# Load farm_output.gpkg and dissolve spray zones into contiguous polygons
# ---------------------------------------------------------------------------

def cell_rates_gpa(cells):
    """Per-cell rate in gal/acre from spray_zones' "rate" (+ "rate_unit"), or
    None when the GeoPackage has no rates (older GeoPackages, or no --spray-rates)."""
    if "rate" not in cells.columns or cells["rate"].isna().all():
        return None
    factor = 1.0
    if "rate_unit" in cells.columns:
        factor = cells["rate_unit"].map(lambda u: GPA_PER_LHA if u == "L/ha" else 1.0)
    return cells["rate"].astype(float) * factor


def parse_level_rates(tokens):
    """['Low=1', 'High=5'] -> {'Low': 1.0, 'High': 5.0}; SystemExit on a bad entry."""
    rates = {}
    for tok in tokens:
        name, sep, value = str(tok).partition("=")
        name = name.strip()
        try:
            rate = float(value)
        except ValueError:
            rate = None
        if not sep or not name or rate is None or rate != rate:
            raise SystemExit(f"--level-rates: '{tok}' is not LEVEL=RATE (e.g. High=5).")
        if rate < 0:
            raise SystemExit(f"--level-rates: rate for '{name}' must not be negative.")
        if name in rates:
            raise SystemExit(f"--level-rates: level '{name}' is given twice.")
        rates[name] = rate
    return rates


def apply_level_rates(cells, level_rates, rate_unit, dispersion_rate_gpa, warnings):
    """Set each cell's rate / rate_unit / volume from its spray_decision.
    Replaces any rates the GeoPackage carried. Returns the new cells frame."""
    cells = cells.copy()
    decisions = set(cells["spray_decision"].dropna()) if len(cells) else set()
    sprayed = sorted(d for d in decisions if d != "No")
    for name in sorted(set(level_rates) - decisions):
        if name == "No":
            continue
        warnings.append(f"Level '{name}' has a rate but no cell in the GeoPackage has it "
                        f"(levels present: {', '.join(sprayed) or 'none'}).")
    if level_rates.get("No"):
        warnings.append("A rate for 'No' is ignored: 'No' cells are never sprayed.")
    fallback = dispersion_rate_gpa / (GPA_PER_LHA if rate_unit == "L/ha" else 1.0)
    missing = [d for d in sprayed if d not in level_rates]
    if missing:
        warnings.append(f"No rate given for level(s) {', '.join(missing)}; planned at the dispersion rate "
                        f"{dispersion_rate_gpa:g} gal/acre.")
    if "rate" in cells.columns and cells["rate"].notna().any():
        print("Level rates replace the rates stored in the GeoPackage.")
    rate_of = {d: level_rates.get(d, fallback) for d in sprayed}
    rate_of["No"] = 0.0
    cells["rate"] = cells["spray_decision"].map(rate_of).astype(float)
    cells["rate_unit"] = rate_unit
    if "area_m2" in cells.columns:
        cells["volume"] = cells["rate"] * cells["area_m2"].astype(float) / RATE_UNIT_M2[rate_unit]
    elif "volume" in cells.columns:
        cells = cells.drop(columns=["volume"])   # stale; volume falls back to rate x zone area
    return cells


def planned_volume(cells):
    """(total, unit, total_gal) of the "volume" column over sprayed cells, or None."""
    if "volume" not in cells.columns or cells["volume"].isna().all():
        return None
    active = cells[cells["spray_decision"] != "No"]
    total = float(active["volume"].fillna(0).sum())
    unit = "gal"
    if "rate_unit" in cells.columns and (active["rate_unit"] == "L/ha").any():
        unit = "L"
    return total, unit, (total * GAL_PER_L if unit == "L" else total)


def load_spray_zone_polygons(gpkg_path, cells=None):
    """
    Returns a list of dicts: {polygon (shapely, lat/lon), decision, area_acres, rate_gpa}
    One entry per contiguous dissolved zone (spray_decision != "No"). When the
    cells carry rates, cells are grouped by rate first, so each zone has one
    rate; otherwise rate_gpa is None (the uniform --dispersion-rate-gpa applies).
    """
    if cells is None:
        cells = gpd.read_file(gpkg_path, layer="spray_zones")
    active = cells[cells["spray_decision"] != "No"].copy()

    if active.empty:
        return []

    rates = cell_rates_gpa(active)
    if rates is None:
        groups = [(None, active)]
    else:
        active["_rate_gpa"] = rates.round(6)
        groups = list(active.groupby("_rate_gpa", dropna=False))

    results = []
    for rate_gpa, group in groups:
        rate = None if rate_gpa is None or rate_gpa != rate_gpa else float(rate_gpa)  # NaN -> None
        results.extend(_zones_of(group, active, rate))
    return results


def _zones_of(group, active, rate_gpa):
    dissolved = group.dissolve()
    zones = dissolved.explode(index_parts=False).reset_index(drop=True)

    results = []
    for _, zone_row in zones.iterrows():
        poly = zone_row.geometry
        centroid = poly.centroid

        # Re-derive a representative spray_decision for this dissolved zone:
        # whichever original cells fall inside it, take the "worst" (most
        # severe / highest-priority) decision present, so custom-mode zones
        # with mixed bands never under-spray.
        overlapping = group[group.intersects(poly)]
        decisions_present = overlapping["spray_decision"].unique().tolist()

        # Accurate area via local-ft projection (not naive degree^2)
        local_coords = [
            latlon_to_local_ft(lat, lon, centroid.y, centroid.x)
            for lon, lat in poly.exterior.coords
        ]
        from shapely.geometry import Polygon as ShapelyPolygon
        local_poly = ShapelyPolygon(local_coords)
        area_acres = local_poly.area / 43560.0

        results.append({
            "polygon": poly,
            "decisions_present": decisions_present,
            "area_acres": area_acres,
            "centroid": (centroid.y, centroid.x),
            "rate_gpa": rate_gpa,
        })

    return results


def field_centre(gpkg_path, cells):
    """(lat, lon) of the farm_boundary centroid, else of the spray zones' cells."""
    try:
        fb = gpd.read_file(gpkg_path, layer="farm_boundary")
        if len(fb) and not fb.geometry.is_empty.all():
            geom = fb.geometry.union_all() if hasattr(fb.geometry, "union_all") else fb.geometry.unary_union
            c = geom.centroid
            return c.y, c.x
    except Exception:
        pass
    geom = cells.geometry.union_all() if hasattr(cells.geometry, "union_all") else cells.geometry.unary_union
    c = geom.centroid
    return c.y, c.x


# ---------------------------------------------------------------------------
# Boustrophedon coverage path generation, per zone
# ---------------------------------------------------------------------------

def generate_zone_coverage_path(polygon_latlon, swath_ft):
    """
    Returns an ordered list of (lat, lon) points forming a lawnmower path
    that covers polygon_latlon, spaced by swath_ft.
    """
    centroid = polygon_latlon.centroid
    origin_lat, origin_lon = centroid.y, centroid.x

    # Convert to local feet coordinates centered on the zone's centroid
    local_coords = [
        latlon_to_local_ft(lat, lon, origin_lat, origin_lon)
        for lon, lat in polygon_latlon.exterior.coords
    ]
    from shapely.geometry import Polygon as ShapelyPolygon
    local_poly = ShapelyPolygon(local_coords)

    # Find sweep direction: align with the longest edge of the minimum
    # rotated bounding rectangle, so lawnmower lines run the "long way"
    # across the field (fewer turns).
    mrr = local_poly.minimum_rotated_rectangle
    mrr_coords = list(mrr.exterior.coords)[:4]
    edge_lengths = []
    for i in range(4):
        x1, y1 = mrr_coords[i]
        x2, y2 = mrr_coords[(i + 1) % 4]
        edge_lengths.append((math.hypot(x2 - x1, y2 - y1), x2 - x1, y2 - y1))
    edge_lengths.sort(key=lambda e: e[0], reverse=True)
    _, dx, dy = edge_lengths[0]
    sweep_angle_deg = math.degrees(math.atan2(dy, dx))

    # Rotate the polygon so the sweep direction aligns with the x-axis
    rotated_poly = shapely_rotate(local_poly, -sweep_angle_deg, origin=(0, 0), use_radians=False)
    minx, miny, maxx, maxy = rotated_poly.bounds

    # Generate horizontal scan lines spaced by swath_ft
    lines_of_points = []
    y = miny + swath_ft / 2.0
    while y < maxy:
        scan_line = LineString([(minx - 10, y), (maxx + 10, y)])
        clipped = scan_line.intersection(rotated_poly)

        segment_points = []
        if clipped.is_empty:
            y += swath_ft
            continue
        elif clipped.geom_type == "LineString":
            segment_points = list(clipped.coords)
        elif clipped.geom_type == "MultiLineString":
            for part in clipped.geoms:
                segment_points.extend(list(part.coords))
            segment_points.sort(key=lambda p: p[0])
        else:
            y += swath_ft
            continue

        lines_of_points.append(segment_points)
        y += swath_ft

    if not lines_of_points:
        # Zone smaller than swath width -- single pass through centroid
        lines_of_points = [[(minx, (miny + maxy) / 2.0), (maxx, (miny + maxy) / 2.0)]]

    # Boustrophedon ordering: alternate direction each line
    path_local = []
    for idx, line_pts in enumerate(lines_of_points):
        if idx % 2 == 1:
            line_pts = list(reversed(line_pts))
        path_local.extend(line_pts)

    # Rotate path back to original orientation and convert back to lat/lon
    path_latlon = []
    cos_a, sin_a = math.cos(math.radians(sweep_angle_deg)), math.sin(math.radians(sweep_angle_deg))
    for x, y in path_local:
        x_rot = x * cos_a - y * sin_a
        y_rot = x * sin_a + y * cos_a
        lat, lon = local_ft_to_latlon(x_rot, y_rot, origin_lat, origin_lon)
        path_latlon.append((lat, lon))

    return path_latlon


# ---------------------------------------------------------------------------
# Order zones (simple greedy nearest-neighbor from home)
# ---------------------------------------------------------------------------

def order_zones_nearest_neighbor(zones, home_lat, home_lon):
    remaining = list(zones)
    ordered = []
    current_pos = (home_lat, home_lon)

    while remaining:
        remaining.sort(key=lambda z: distance_ft(current_pos, z["centroid"], home_lat))
        nearest = remaining.pop(0)
        ordered.append(nearest)
        current_pos = nearest["centroid"]

    return ordered


# ---------------------------------------------------------------------------
# Assemble full raw waypoint sequence (transit + spray legs)
# ---------------------------------------------------------------------------

def assemble_raw_waypoints(ordered_zones, swath_ft, flight_height_ft, control=None):
    """
    Returns a flat list of {lat, lon, alt, spraying} dicts covering every
    zone in order, including the coverage path points for each zone.
    Transit between zones is implicit -- consumers connect consecutive
    points directly.

    control (optional): zone -> {speed_fps, volume_gal_per_ft, rate_gpa,
    speed_mph, flow_gpm}, attached to the zone's points for graded rates.
    """
    raw = []
    for zone in ordered_zones:
        path = generate_zone_coverage_path(zone["polygon"], swath_ft)
        extra = control(zone) if control else {}
        for lat, lon in path:
            raw.append({"lat": lat, "lon": lon, "alt": flight_height_ft, "spraying": True, **extra})

    return raw


# ---------------------------------------------------------------------------
# Speed calculation
# ---------------------------------------------------------------------------

def compute_speed_mph(nozzle_flow_rate_gpm, dispersion_rate_gpa, swath_ft):
    """
    Standard ag-spray rate formula:
        GPA = (GPM * 5940) / (MPH * swath_ft)
    Rearranged for speed:
        MPH = (GPM * 5940) / (GPA * swath_ft)
    """
    return (nozzle_flow_rate_gpm * 5940.0) / (dispersion_rate_gpa * swath_ft)


# ---------------------------------------------------------------------------
# Charge-cycle segmentation
# ---------------------------------------------------------------------------

def segment_into_cycles(raw_waypoints, home_lat, home_lon,
                         speed_fps, transit_speed_fps,
                         volume_gal_per_ft,
                         battery_budget_s, tank_budget_gal):
    """
    Walks raw_waypoints in order, tracking cumulative flight time and
    spray volume since the last home departure. Whenever adding the next
    waypoint (plus the time needed to still get home afterward) would
    exceed either budget, closes the current cycle with a return-to-home
    leg and starts a new cycle from home, resuming at the SAME next
    waypoint (checkpoint) rather than skipping it.
    """
    cycles = []
    current_cycle = {
        "waypoints": [{"lat": home_lat, "lon": home_lon, "alt": 0, "action": "HOME", "spraying": False}],
        "cum_time": 0.0,
        "cum_volume": 0.0,
    }
    current_pos = (home_lat, home_lon)
    i = 0
    warnings = []

    while i < len(raw_waypoints):
        wp = raw_waypoints[i]
        seg_len_ft = distance_ft(current_pos, (wp["lat"], wp["lon"]), home_lat)
        spraying = wp["spraying"]
        seg_time = seg_len_ft / (wp.get("speed_fps", speed_fps) if spraying else transit_speed_fps)
        seg_vol = seg_len_ft * wp.get("volume_gal_per_ft", volume_gal_per_ft) if spraying else 0.0

        time_home_from_wp = distance_ft((wp["lat"], wp["lon"]), (home_lat, home_lon), home_lat) / transit_speed_fps

        projected_time = current_cycle["cum_time"] + seg_time + time_home_from_wp
        projected_volume = current_cycle["cum_volume"] + seg_vol

        needs_break = (projected_time > battery_budget_s) or (projected_volume > tank_budget_gal)
        is_fresh_cycle = len(current_cycle["waypoints"]) == 1  # only the HOME point so far

        if needs_break and not is_fresh_cycle:
            time_home_from_current = distance_ft(current_pos, (home_lat, home_lon), home_lat) / transit_speed_fps
            current_cycle["waypoints"].append(
                {"lat": home_lat, "lon": home_lon, "alt": 0, "action": "RTL", "spraying": False}
            )
            current_cycle["cum_time"] += time_home_from_current
            cycles.append(current_cycle)

            current_cycle = {
                "waypoints": [{"lat": home_lat, "lon": home_lon, "alt": 0, "action": "HOME", "spraying": False}],
                "cum_time": 0.0,
                "cum_volume": 0.0,
            }
            current_pos = (home_lat, home_lon)
            continue  # retry same waypoint i from the fresh cycle

        if needs_break and is_fresh_cycle:
            # Even starting fresh from home, this single leg alone exceeds
            # one cycle's budget. Can't split further at this granularity
            # -- add it anyway and warn.
            warnings.append(
                f"Waypoint {i} alone exceeds per-cycle budget "
                f"(time={seg_time:.0f}s, vol={seg_vol:.2f}gal) -- added anyway."
            )

        current_cycle["waypoints"].append({
            "lat": wp["lat"], "lon": wp["lon"], "alt": wp["alt"],
            "action": "SPRAY" if spraying else "TRANSIT",
            "spraying": spraying,
            **{k: wp[k] for k in ("rate_gpa", "speed_mph", "flow_gpm") if k in wp},
        })
        current_cycle["cum_time"] += seg_time
        current_cycle["cum_volume"] += seg_vol
        current_pos = (wp["lat"], wp["lon"])
        i += 1

    # Close the final cycle
    final_time_home = distance_ft(current_pos, (home_lat, home_lon), home_lat) / transit_speed_fps
    current_cycle["waypoints"].append(
        {"lat": home_lat, "lon": home_lon, "alt": 0, "action": "RTL", "spraying": False}
    )
    current_cycle["cum_time"] += final_time_home
    cycles.append(current_cycle)

    return cycles, warnings


def mark_spray_transitions(cycle_waypoints):
    """
    Post-processes a cycle's waypoint list: the first point entering a
    spraying run gets action SPRAY_ON, the last point of that run gets
    SPRAY_OFF, interior spraying points stay SPRAY, HOME/RTL untouched.
    """
    n = len(cycle_waypoints)
    for idx, wp in enumerate(cycle_waypoints):
        if wp["action"] != "SPRAY":
            continue
        prev_spraying = idx > 0 and cycle_waypoints[idx - 1]["spraying"]
        next_spraying = idx < n - 1 and cycle_waypoints[idx + 1]["spraying"]

        if not prev_spraying and next_spraying:
            wp["action"] = "SPRAY_ON"
        elif prev_spraying and not next_spraying:
            wp["action"] = "SPRAY_OFF"
        elif not prev_spraying and not next_spraying:
            wp["action"] = "SPRAY_ON_OFF"  # single isolated spray point


# ---------------------------------------------------------------------------
# Output writers
# ---------------------------------------------------------------------------

def write_flight_plan_json(cycles, outdir, meta):
    out_path = os.path.join(outdir, "flight_plan.json")
    payload = {
        "meta": meta,
        "cycles": [
            {
                "cycle_id": idx + 1,
                "cum_time_s": round(cycle["cum_time"], 1),
                "cum_volume_gal": round(cycle["cum_volume"], 2),
                "waypoints": [
                    {"seq": seq, "lat": wp["lat"], "lon": wp["lon"], "alt": wp["alt"], "action": wp["action"],
                     **{k: round(wp[k], 4) for k in ("rate_gpa", "speed_mph", "flow_gpm") if k in wp}}
                    for seq, wp in enumerate(cycle["waypoints"])
                ],
            }
            for idx, cycle in enumerate(cycles)
        ],
    }
    with open(out_path, "w") as f:
        json.dump(payload, f, indent=2)
    return out_path


def write_flight_plan_gpkg(cycles, outdir):
    path_rows, point_rows = [], []
    for idx, cycle in enumerate(cycles):
        coords = [(wp["lon"], wp["lat"]) for wp in cycle["waypoints"]]
        if len(coords) >= 2:
            path_rows.append({"geometry": LineString(coords), "cycle_id": idx + 1})
        for seq, wp in enumerate(cycle["waypoints"]):
            point_rows.append({
                "geometry": Point(wp["lon"], wp["lat"]),
                "cycle_id": idx + 1,
                "seq": seq,
                "action": wp["action"],
                "altitude": wp["alt"],
                "rate_gpa": wp.get("rate_gpa"),
                "speed_mph": wp.get("speed_mph"),
            })

    gdf_path = gpd.GeoDataFrame(path_rows, geometry="geometry", crs="EPSG:4326")
    gdf_points = gpd.GeoDataFrame(point_rows, geometry="geometry", crs="EPSG:4326")

    out_path = os.path.join(outdir, "flight_plan.gpkg")
    gdf_path.to_file(out_path, layer="planned_path", driver="GPKG")
    gdf_points.to_file(out_path, layer="planned_waypoints", driver="GPKG")
    return out_path


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    parser = argparse.ArgumentParser(description="Generate a spray-drone flight plan from farm_output.gpkg")
    parser.add_argument("--gpkg", required=True, help="Path to farm_output.gpkg")
    parser.add_argument("--outdir", required=True, help="Output directory")

    parser.add_argument("--nozzle-swath-ft", type=float, required=True,
                         help="Ground width covered by the spray nozzles per pass (feet)")
    parser.add_argument("--flight-height-ft", type=float, required=True,
                         help="Flight altitude during spraying (feet)")

    parser.add_argument("--tank-capacity-gal", type=float, required=True,
                         help="Spray tank capacity (gallons)")
    parser.add_argument("--nozzle-flow-rate-gpm", type=float, required=True,
                         help="Total nozzle flow rate (gallons/minute)")
    parser.add_argument("--dispersion-rate-gpa", type=float, required=True,
                         help="Target application rate (gallons per acre)")

    parser.add_argument("--battery-time-min", type=float, required=True,
                         help="Max flight endurance per charge (minutes)")
    parser.add_argument("--battery-reserve-pct", type=float, default=20.0,
                         help="Safety reserve held back from battery budget (default 20%%)")

    parser.add_argument("--transit-speed-mph", type=float, default=None,
                         help="Speed during non-spraying transit legs (default: same as spray speed)")

    parser.add_argument("--home-lat", type=float, default=None,
                         help="Home/launch point latitude (default: field centre)")
    parser.add_argument("--home-lon", type=float, default=None,
                         help="Home/launch point longitude (default: field centre)")

    g = parser.add_argument_group("graded rates (per spray level)")
    g.add_argument("--level-rates", nargs="*", default=None, metavar="LEVEL=RATE",
                   help="Rate per spray level, e.g. Low=1 Medium=3 High=5 (binary mode: Yes=2). "
                        "Overrides rates stored in the GeoPackage.")
    g.add_argument("--rate-unit", choices=["gal/acre", "L/ha"], default="gal/acre",
                   help="Unit of --level-rates (default gal/acre)")
    g.add_argument("--rate-control", choices=["speed", "flow"], default="speed",
                   help="speed (default): fixed nozzle flow, ground speed set per zone; "
                        "flow: one ground speed (from --dispersion-rate-gpa), flow set per zone")
    g.add_argument("--min-rate-gpa", type=float, default=None,
                   help="Warn when a zone's rate is below this (drone/product minimum volume)")
    g.add_argument("--max-flow-gpm", type=float, default=None,
                   help="flow control: warn when a zone needs more flow than this")
    g.add_argument("--max-speed-mph", type=float, default=None,
                   help="speed control: warn when a zone needs a faster ground speed than this")

    args = parser.parse_args()
    os.makedirs(args.outdir, exist_ok=True)

    plan_warnings = []
    cells = gpd.read_file(args.gpkg, layer="spray_zones")
    level_rates = parse_level_rates(args.level_rates) if args.level_rates else None
    if level_rates:
        cells = apply_level_rates(cells, level_rates, args.rate_unit, args.dispersion_rate_gpa, plan_warnings)
        print("Level rates: " + ", ".join(f"{k} = {v:g} {args.rate_unit}" for k, v in level_rates.items()))
    zones = load_spray_zone_polygons(args.gpkg, cells)
    if not zones:
        raise SystemExit("No spray zones (spray_decision != 'No') found in the GeoPackage.")

    total_area_acres = sum(z["area_acres"] for z in zones)
    print(f"Found {len(zones)} spray zone(s), total area {total_area_acres:.2f} acres")

    if args.home_lat is None or args.home_lon is None or (args.home_lat == 0 and args.home_lon == 0):
        if (args.home_lat is None) != (args.home_lon is None):
            raise SystemExit("Give both --home-lat and --home-lon, or neither (field centre).")
        args.home_lat, args.home_lon = field_centre(args.gpkg, cells)
        print(f"Home point: field centre {args.home_lat:.6f}, {args.home_lon:.6f}")
    else:
        clat, clon = field_centre(args.gpkg, cells)
        far_ft = distance_ft((args.home_lat, args.home_lon), (clat, clon), clat)
        if far_ft > FAR_HOME_FT:
            plan_warnings.append(
                f"Home point ({args.home_lat:.6f}, {args.home_lon:.6f}) is {far_ft * 0.3048 / 1000:.1f} km from "
                f"the field centre ({clat:.6f}, {clon:.6f}). Check --home-lat/--home-lon, or leave them blank "
                f"to start from the field centre.")

    speed_mph = compute_speed_mph(args.nozzle_flow_rate_gpm, args.dispersion_rate_gpa, args.nozzle_swath_ft)
    graded = any(z["rate_gpa"] is not None for z in zones)
    zone_rates = []
    if graded:
        kept = []
        for z in zones:
            if z["rate_gpa"] is None:
                plan_warnings.append(f"A {z['area_acres']:.3f} acre zone has no rate in the GeoPackage; "
                                     f"planned at --dispersion-rate-gpa {args.dispersion_rate_gpa:g}.")
                z["rate_gpa"] = args.dispersion_rate_gpa
            if not z["rate_gpa"] or z["rate_gpa"] <= 0:
                plan_warnings.append(f"A {z['area_acres']:.3f} acre zone ({', '.join(map(str, z['decisions_present']))}) "
                                     f"has rate 0 and is not flown.")
                continue
            kept.append(z)
        zones = kept
        if not zones:
            raise SystemExit("Every spray zone has rate 0 -- nothing to fly.")

    def zone_control(z):
        rate = z["rate_gpa"]
        if rate is None:
            return {}
        if args.rate_control == "speed":
            mph = compute_speed_mph(args.nozzle_flow_rate_gpm, rate, args.nozzle_swath_ft)
            flow = args.nozzle_flow_rate_gpm
        else:
            mph = speed_mph
            flow = rate * mph * args.nozzle_swath_ft / 5940.0
        return {"rate_gpa": rate, "speed_mph": mph, "flow_gpm": flow,
                "speed_fps": mph * 5280.0 / 3600.0,
                "volume_gal_per_ft": (args.nozzle_swath_ft * rate) / 43560.0}

    if graded:
        seen = {}
        for z in zones:
            c = zone_control(z)
            seen.setdefault(round(c["rate_gpa"], 6), c)
        for rate, c in sorted(seen.items()):
            zone_rates.append({"rate_gpa": rate, "speed_mph": round(c["speed_mph"], 2), "flow_gpm": round(c["flow_gpm"], 4)})
            print(f"  zone rate {rate:g} gal/acre -> {c['speed_mph']:.2f} mph at {c['flow_gpm']:.3f} gpm")
            if args.min_rate_gpa is not None and rate < args.min_rate_gpa:
                plan_warnings.append(f"Zone rate {rate:g} gal/acre is below the minimum {args.min_rate_gpa:g} gal/acre.")
            if args.rate_control == "flow" and args.max_flow_gpm is not None and c["flow_gpm"] > args.max_flow_gpm:
                plan_warnings.append(f"Zone rate {rate:g} gal/acre needs {c['flow_gpm']:.3f} gpm, above the "
                                     f"maximum flow {args.max_flow_gpm:g} gpm.")
            if args.rate_control == "speed" and args.max_speed_mph is not None and c["speed_mph"] > args.max_speed_mph:
                plan_warnings.append(f"Zone rate {rate:g} gal/acre needs {c['speed_mph']:.2f} mph, above the "
                                     f"maximum speed {args.max_speed_mph:g} mph (rate will be over-applied).")
    elif args.min_rate_gpa is not None and args.dispersion_rate_gpa < args.min_rate_gpa:
        plan_warnings.append(f"Dispersion rate {args.dispersion_rate_gpa:g} gal/acre is below the minimum "
                             f"{args.min_rate_gpa:g} gal/acre.")

    ordered_zones = order_zones_nearest_neighbor(zones, args.home_lat, args.home_lon)
    raw_waypoints = assemble_raw_waypoints(ordered_zones, args.nozzle_swath_ft, args.flight_height_ft,
                                           zone_control if graded else None)

    speed_fps = speed_mph * 5280.0 / 3600.0
    transit_speed_mph = args.transit_speed_mph or speed_mph
    transit_speed_fps = transit_speed_mph * 5280.0 / 3600.0

    volume_gal_per_ft = (args.nozzle_swath_ft * args.dispersion_rate_gpa) / 43560.0

    battery_budget_s = args.battery_time_min * 60.0 * (1 - args.battery_reserve_pct / 100.0)
    tank_budget_gal = args.tank_capacity_gal

    print(f"Computed spray speed: {speed_mph:.2f} mph (transit speed: {transit_speed_mph:.2f} mph)")
    print(f"Battery budget per cycle: {battery_budget_s/60:.1f} min (after reserve)")
    print(f"Tank budget per cycle: {tank_budget_gal:.2f} gal")

    cycles, warnings = segment_into_cycles(
        raw_waypoints, args.home_lat, args.home_lon,
        speed_fps, transit_speed_fps, volume_gal_per_ft,
        battery_budget_s, tank_budget_gal,
    )

    for cycle in cycles:
        mark_spray_transitions(cycle["waypoints"])

    warnings = plan_warnings + warnings
    for w in warnings:
        print(f"WARNING: {w}")

    # Total spray volume: the GeoPackage's own per-cell volumes when present
    # (equals the total the GeoPackage step printed), else rate x zone area.
    pv = planned_volume(cells)
    if pv is not None:
        total_volume, volume_unit, total_gal = pv
        volume_source = "gpkg"
    else:
        total_gal = sum((z["rate_gpa"] or args.dispersion_rate_gpa) * z["area_acres"] for z in zones)
        total_volume, volume_unit, volume_source = total_gal, "gal", "rate_x_area"
    tank_loads = max(1, math.ceil(total_gal / args.tank_capacity_gal - 1e-9)) if args.tank_capacity_gal > 0 else None
    refills = (tank_loads - 1) if tank_loads else None

    meta = {
        "total_spray_zones": len(zones),
        "total_area_acres": round(total_area_acres, 3),
        "speed_mph": round(speed_mph, 2),
        "transit_speed_mph": round(transit_speed_mph, 2),
        "nozzle_swath_ft": args.nozzle_swath_ft,
        "flight_height_ft": args.flight_height_ft,
        "tank_capacity_gal": args.tank_capacity_gal,
        "dispersion_rate_gpa": args.dispersion_rate_gpa,
        "battery_time_min": args.battery_time_min,
        "num_charge_cycles": len(cycles),
        "home": {"lat": args.home_lat, "lon": args.home_lon},
        "rate_source": ("level_rates" if level_rates else "gpkg") if graded else "uniform",
        "level_rates": level_rates,
        "level_rate_unit": args.rate_unit if level_rates else None,
        "rate_control": args.rate_control if graded else None,
        "zone_rates": zone_rates,
        "total_spray_volume": round(total_volume, 4),
        "volume_unit": volume_unit,
        "volume_source": volume_source,
        "total_spray_volume_gal": round(total_gal, 4),
        "tank_loads": tank_loads,
        "tank_refills": refills,
        "warnings": warnings,
    }

    json_path = write_flight_plan_json(cycles, args.outdir, meta)
    gpkg_path = write_flight_plan_gpkg(cycles, args.outdir)

    print()
    print(f"Wrote: {json_path}")
    print(f"Wrote: {gpkg_path}")
    print(f"Total spray volume: {total_volume:.2f} {volume_unit}"
          + (f" ({total_gal:.2f} gal)" if volume_unit != "gal" else "")
          + (" -- sum of rate x cell area" if volume_source == "gpkg" else " -- rate x zone area"))
    if tank_loads:
        print(f"Tank: {tank_loads} load(s) of {args.tank_capacity_gal:g} gal, {refills} refill(s)")
    print(f"Total charge cycles required: {len(cycles)}")
    for idx, cycle in enumerate(cycles):
        print(f"  Cycle {idx+1}: {cycle['cum_time']/60:.1f} min, {cycle['cum_volume']:.2f} gal, "
              f"{len(cycle['waypoints'])} waypoints")


if __name__ == "__main__":
    main()