#!/usr/bin/env python3
"""Checks for generate_flight_plan.py: graded rates, volume totals, home point,
and that a GeoPackage without rates is planned exactly as before.

Run: python tests/test_flight_plan.py
The "before" reference is the committed script (git show HEAD:...), so the
backward-compatibility check needs a git checkout.
"""
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile

import geopandas as gpd
from pyproj import CRS
from shapely.geometry import box

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(os.path.dirname(HERE), "generate_flight_plan.py")
LAT0, LON0 = 40.00916, -83.01586
CELL_M = 6.096  # 20 ft
results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print(f"{'PASS' if cond else 'FAIL'}  {name}  {detail}")


def make_gpkg(path, with_rates, unit="gal/acre"):
    """6 x 4 grid of 20 ft cells: a Low block, a High block, the rest No."""
    utm = CRS.from_epsg(32617)
    x0, y0 = gpd.GeoSeries.from_xy([LON0], [LAT0], crs=4326).to_crs(utm).iloc[0].coords[0]
    rows = []
    for c in range(6):
        for r in range(4):
            decision = "Low" if c < 2 and r < 2 else "High" if c >= 4 and r >= 2 else "No"
            rows.append({"geometry": box(x0 + c * CELL_M, y0 + r * CELL_M, x0 + (c + 1) * CELL_M, y0 + (r + 1) * CELL_M),
                         "cell_id": len(rows), "spray_decision": decision})
    g = gpd.GeoDataFrame(rows, geometry="geometry", crs=utm)
    if with_rates:
        rate = {"No": 0.0, "Low": 1.0, "High": 5.0}
        if unit == "L/ha":
            rate = {k: v / 0.106907 for k, v in rate.items()}
        per_unit = 4046.8564224 if unit == "gal/acre" else 10000.0
        g["rate"] = g["spray_decision"].map(rate)
        g["volume"] = (g["rate"] * g.geometry.area / per_unit).round(4)
        g["rate_unit"] = unit
    fb = gpd.GeoDataFrame({"name": ["farm_boundary"]}, geometry=[g.geometry.union_all()], crs=utm)
    g.to_crs(4326).to_file(path, layer="spray_zones", driver="GPKG")
    fb.to_crs(4326).to_file(path, layer="farm_boundary", driver="GPKG")
    return g


def run(script, gpkg, outdir, extra=()):
    args = [sys.executable, script, "--gpkg", gpkg, "--outdir", outdir,
            "--nozzle-swath-ft", "10", "--flight-height-ft", "10", "--tank-capacity-gal", "0.05",
            "--nozzle-flow-rate-gpm", "0.5", "--dispersion-rate-gpa", "2", "--battery-time-min", "18",
            "--battery-reserve-pct", "20", *extra]
    r = subprocess.run(args, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout, r.stderr)
        raise RuntimeError("generate_flight_plan.py failed")
    with open(os.path.join(outdir, "flight_plan.json")) as fh:
        return r.stdout, json.load(fh)


d = tempfile.mkdtemp(prefix="fp_")
HOME = ["--home-lat", str(LAT0 - 0.0003), "--home-lon", str(LON0 - 0.0003)]

# 1. no rates: identical plan to the committed script
plain = os.path.join(d, "plain.gpkg")
make_gpkg(plain, with_rates=False)
old_script = os.path.join(d, "old_generate_flight_plan.py")
old = subprocess.run(["git", "show", "HEAD:jobs/flight_plan_generator/generate_flight_plan.py"],
                     capture_output=True, text=True, cwd=HERE)
if old.returncode == 0:
    with open(old_script, "w") as fh:
        fh.write(old.stdout)
    _, p_old = run(old_script, plain, os.path.join(d, "old"), HOME)
    _, p_new = run(SCRIPT, plain, os.path.join(d, "new"), HOME)
    same_cycles = p_old["cycles"] == p_new["cycles"]
    same_meta = all(p_new["meta"][k] == v for k, v in p_old["meta"].items())
    check("no rates: same waypoints and cycles as before", same_cycles)
    check("no rates: old meta keys unchanged", same_meta)
    check("no rates: rate_source uniform", p_new["meta"]["rate_source"] == "uniform")
else:
    print("SKIP  backward compatibility (no git history)")

# 2. graded rates
graded = os.path.join(d, "graded.gpkg")
cells = make_gpkg(graded, with_rates=True)
out, plan = run(SCRIPT, graded, os.path.join(d, "graded"), HOME)
m = plan["meta"]
exp_total = float(cells[cells.spray_decision != "No"].volume.sum())
check("graded: rates read from the GeoPackage", m["rate_source"] == "gpkg"
      and sorted(z["rate_gpa"] for z in m["zone_rates"]) == [1.0, 5.0], str(m["zone_rates"]))
check("graded: total volume = sum of cell volumes", abs(m["total_spray_volume"] - exp_total) < 1e-3,
      f"{m['total_spray_volume']} vs {exp_total:.4f}")
check("graded: total volume printed", f"Total spray volume: {exp_total:.2f} gal" in out)
loads = math.ceil(exp_total / 0.05)
check("graded: tank loads and refills", m["tank_loads"] == loads and m["tank_refills"] == loads - 1,
      f"{m['tank_loads']} loads, {m['tank_refills']} refills")
speeds = {z["rate_gpa"]: z["speed_mph"] for z in m["zone_rates"]}
check("graded (speed control): 5x the rate -> 1/5 the speed", abs(speeds[1.0] / speeds[5.0] - 5) < 1e-6, str(speeds))
wps = [w for c in plan["cycles"] for w in c["waypoints"] if "rate_gpa" in w]
check("graded: spray waypoints carry their rate and speed", wps and {w["rate_gpa"] for w in wps} == {1.0, 5.0})

out, plan = run(SCRIPT, graded, os.path.join(d, "flow"), HOME + ["--rate-control", "flow", "--max-flow-gpm", "1"])
flows = {z["rate_gpa"]: z["flow_gpm"] for z in plan["meta"]["zone_rates"]}
check("flow control: one speed, flow scales with rate", abs(flows[5.0] / flows[1.0] - 5) < 1e-6, str(flows))
check("flow control: warns above maximum flow", any("above the maximum flow" in w for w in plan["meta"]["warnings"]))

_, plan = run(SCRIPT, graded, os.path.join(d, "minrate"), HOME + ["--min-rate-gpa", "2"])
check("warns when a zone rate is below the minimum", any("below the minimum" in w for w in plan["meta"]["warnings"]))

# 3. L/ha GeoPackage: same plan in gal/acre, volume reported in litres
lha = os.path.join(d, "lha.gpkg")
cells_l = make_gpkg(lha, with_rates=True, unit="L/ha")
_, plan = run(SCRIPT, lha, os.path.join(d, "lha"), HOME)
check("L/ha: rates converted to gal/acre", sorted(round(z["rate_gpa"], 4) for z in plan["meta"]["zone_rates"]) == [1.0, 5.0])
check("L/ha: volume in litres", plan["meta"]["volume_unit"] == "L")

# 4. home point
out, plan = run(SCRIPT, graded, os.path.join(d, "nohome"))
fb = gpd.read_file(graded, layer="farm_boundary").geometry.iloc[0].centroid
h = plan["meta"]["home"]
check("no home given: field centre", abs(h["lat"] - fb.y) < 1e-9 and abs(h["lon"] - fb.x) < 1e-9, str(h))
_, plan = run(SCRIPT, graded, os.path.join(d, "zero"), ["--home-lat", "0", "--home-lon", "0"])
check("home 0, 0: field centre", abs(plan["meta"]["home"]["lat"] - fb.y) < 1e-9)
_, plan = run(SCRIPT, graded, os.path.join(d, "far"), ["--home-lat", "10.364036", "--home-lon", "105.420655"])
check("far home point: warned, still used", any("km from the field centre" in w for w in plan["meta"]["warnings"])
      and plan["meta"]["home"]["lat"] == 10.364036)

# 5. rates per level set in the flight plan (--level-rates), GeoPackage has levels only
lv = os.path.join(d, "levels.gpkg")
lv_cells = make_gpkg(lv, with_rates=False)
g = gpd.read_file(lv, layer="spray_zones")
g["area_m2"] = lv_cells["geometry"].area.values           # as generate_geopackage.py writes it
g.to_file(lv, layer="spray_zones", driver="GPKG")
area = {k: float(v) for k, v in lv_cells.assign(a=lv_cells.geometry.area).groupby("spray_decision")["a"].sum().items()}
out, plan = run(SCRIPT, lv, os.path.join(d, "lv"), HOME + ["--level-rates", "Low=1", "High=5"])
m = plan["meta"]
exp = (1 * area["Low"] + 5 * area["High"]) / 4046.8564224
check("level rates: zones flown at the level's rate", m["rate_source"] == "level_rates"
      and sorted(z["rate_gpa"] for z in m["zone_rates"]) == [1.0, 5.0], str(m["zone_rates"]))
check("level rates: total volume = sum of rate x cell area", abs(m["total_spray_volume"] - exp) < 1e-3,
      f"{m['total_spray_volume']} vs {exp:.4f}")
check("level rates: same plan as rates stored in the GeoPackage",
      plan["cycles"] == run(SCRIPT, graded, os.path.join(d, "graded2"), HOME)[1]["cycles"])

_, plan = run(SCRIPT, graded, os.path.join(d, "override"), HOME + ["--level-rates", "Low=2", "High=4"])
check("level rates override rates stored in the GeoPackage",
      sorted(z["rate_gpa"] for z in plan["meta"]["zone_rates"]) == [2.0, 4.0])

_, plan = run(SCRIPT, lv, os.path.join(d, "lv_missing"), HOME + ["--level-rates", "High=5", "Medium=3"])
w = plan["meta"]["warnings"]
check("level without a rate: dispersion rate + warning",
      sorted(z["rate_gpa"] for z in plan["meta"]["zone_rates"]) == [2.0, 5.0]
      and any("No rate given for level(s) Low" in x for x in w), str(w))
check("rate for a level not in the GeoPackage: warning", any("'Medium' has a rate but no cell" in x for x in w))

_, plan = run(SCRIPT, lv, os.path.join(d, "lv_zero"), HOME + ["--level-rates", "Low=0", "High=5"])
check("level rate 0: not flown", [z["rate_gpa"] for z in plan["meta"]["zone_rates"]] == [5.0]
      and plan["meta"]["total_spray_zones"] == 1)

_, plan = run(SCRIPT, lv, os.path.join(d, "lv_lha"), HOME + ["--level-rates", "Low=100", "High=500", "--rate-unit", "L/ha"])
exp_l = (100 * area["Low"] + 500 * area["High"]) / 10000.0
check("level rates in L/ha: volume in litres", plan["meta"]["volume_unit"] == "L"
      and abs(plan["meta"]["total_spray_volume"] - exp_l) < 1e-3, f"{plan['meta']['total_spray_volume']} vs {exp_l:.4f}")

bad = subprocess.run([sys.executable, SCRIPT, "--gpkg", lv, "--outdir", os.path.join(d, "bad"),
                      "--nozzle-swath-ft", "10", "--flight-height-ft", "10", "--tank-capacity-gal", "1",
                      "--nozzle-flow-rate-gpm", "0.5", "--dispersion-rate-gpa", "2", "--battery-time-min", "18",
                      "--level-rates", "High"], capture_output=True, text=True)
check("malformed level rate refused", bad.returncode != 0 and "LEVEL=RATE" in bad.stderr, bad.stderr.strip()[-80:])

shutil.rmtree(d)
failed = [n for n, ok, _ in results if not ok]
print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
sys.exit(1 if failed else 0)
