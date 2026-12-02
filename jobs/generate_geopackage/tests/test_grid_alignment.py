#!/usr/bin/env python3
"""Checks that two maps of the same flight can be compared cell by cell
(what compare_maps.py needs): fixed-lattice grid, run-only map extent, and the
layers/columns it reads. Synthetic images, no network.

Run: python tests/test_grid_alignment.py
"""
import csv
import json
import os
import subprocess
import sys
import tempfile

import geopandas as gpd
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(os.path.dirname(HERE), "generate_geopackage.py")
LAT0, LON0 = 40.00916, -83.01586
W, H = 4000, 3000
COMPARE = ["--footprint-scope", "all", "--boundary-mode", "auto"]
results = []


def check(name, ok, detail=""):
    results.append(ok)
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}")


def dms(x):
    x = abs(x)
    d = int(x)
    m = int((x - d) * 60)
    return (float(d), float(m), (x - d - m / 60) * 3600)


def make_image(path, lat, lon):
    ex = Image.Exif()
    ex[0x8825] = {1: "N", 2: dms(lat), 3: "W", 4: dms(lon), 17: 0.0}
    Image.new("RGB", (W, H), (60, 120, 40)).save(path, exif=ex)


def flight(d, n=6):
    """n images on a line running east, ~6 m apart."""
    os.makedirs(os.path.join(d, "images"), exist_ok=True)
    names = []
    for i in range(n):
        name = f"img{i}.jpg"
        make_image(os.path.join(d, "images", name), LAT0, LON0 + i * 6 / 85000)
        names.append(name)
    return names


def square(cx, cy, r=60):
    return [{"x": cx - r, "y": cy - r}, {"x": cx + r, "y": cy - r},
            {"x": cx + r, "y": cy + r}, {"x": cx - r, "y": cy + r}]


def write_seg_json(path, dets):
    """Workflow Studio segmentation format."""
    ann = {}
    for name, cx, cy in dets:
        ann.setdefault(name, []).append({"label": "weedy_rice", "score": 0.8, "points": square(cx, cy)})
    with open(path, "w") as fh:
        json.dump({"annotation_type": "segmentation", "annotations": ann}, fh)


def run(d, out, json_path, extra=()):
    cmd = [sys.executable, SCRIPT, "--json", json_path, "--outdir", os.path.join(d, out),
           "--imagedir", os.path.join(d, "images"), "--class-filter", "all", *extra]
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode:
        print(p.stdout, p.stderr)
    return os.path.join(d, out, "output.gpkg")


def cells(gpkg):
    z = gpd.read_file(gpkg, layer="spray_zones")
    return z, {(int(r.grid_col), int(r.grid_row)): r.geometry.wkb for r in z.itertuples()}


with tempfile.TemporaryDirectory() as d:
    names = flight(d)
    write_seg_json(os.path.join(d, "pred.json"), [(names[0], 500, 500), (names[3], 2000, 1500)])
    write_seg_json(os.path.join(d, "truth.json"), [(names[1], 3500, 2500), (names[5], 1000, 400),
                                                   (names[5], 3000, 2000)])

    # 1. same images, different detections -> identical grid
    a, ca = cells(run(d, "pred", os.path.join(d, "pred.json"), COMPARE))
    b, cb = cells(run(d, "truth", os.path.join(d, "truth.json"), COMPARE))
    check("same (grid_col, grid_row) set", set(ca) == set(cb), f"{len(ca)} vs {len(cb)} cells")
    check("identical cell geometries", all(ca[k] == cb[k] for k in ca if k in cb))
    check("grid metadata columns", {"grid_col", "grid_row", "grid_epsg", "grid_cell_m"} <= set(a.columns)
          and a.grid_epsg.nunique() == 1 and a.grid_cell_m.iloc[0] == "9.1440x9.1440",
          f"epsg={a.grid_epsg.iloc[0]} cell={a.grid_cell_m.iloc[0]}")

    # v1-style default (grid over each run's detections): shared cells still line up
    _, da = cells(run(d, "pred_v1", os.path.join(d, "pred.json")))
    _, db = cells(run(d, "truth_v1", os.path.join(d, "truth.json")))
    shared = set(da) & set(db)
    check("default grids sit on the same lattice", shared and all(da[k] == db[k] for k in shared),
          f"{len(shared)} shared cell(s)")

    # 2. a CSV row for an image outside the run changes nothing
    with open(os.path.join(d, "extra.csv"), "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["filename", "lat", "lon", "yaw", "width", "height"])
        w.writerow(["other_survey.jpg", LAT0 + 0.01, LON0 + 0.01, 0, W, H])
    c, cc = cells(run(d, "pred_csv", os.path.join(d, "pred.json"),
                      COMPARE + ["--metadata-csv", os.path.join(d, "extra.csv")]))
    utm = f"EPSG:{int(a.grid_epsg.iloc[0])}"
    fp_a = gpd.read_file(os.path.join(d, "pred", "output.gpkg"), layer="image_footprints")
    fp_c = gpd.read_file(os.path.join(d, "pred_csv", "output.gpkg"), layer="image_footprints")
    bd_a = gpd.read_file(os.path.join(d, "pred", "output.gpkg"), layer="farm_boundary")
    bd_c = gpd.read_file(os.path.join(d, "pred_csv", "output.gpkg"), layer="farm_boundary")
    check("footprints = the run's images only", sorted(fp_c.source_img) == sorted(names),
          f"{len(fp_c)} footprints")
    check("extra CSV row leaves footprints, boundary and grid alone",
          sorted(fp_a.source_img) == sorted(fp_c.source_img)
          and abs(bd_a.to_crs(utm).area.sum() - bd_c.to_crs(utm).area.sum()) < 1e-6 and ca == cc)

    # 3. layers and columns compare_maps.py reads, all in EPSG:4326
    g = os.path.join(d, "pred", "output.gpkg")
    need = {"spray_zones": {"spray_decision", "grid_col", "grid_row", "grid_epsg", "grid_cell_m", "weed_fraction"},
            "weed_patches": set(), "image_footprints": {"source_img"}, "farm_boundary": {"source"}}
    ok = True
    for layer, cols in need.items():
        df = gpd.read_file(g, layer=layer)
        ok &= cols <= set(df.columns) and df.crs.to_epsg() == 4326
    check("compare_maps layers/columns present in EPSG:4326 (count mode)", ok)
    check("weed_patches built from polygons by default",
          len(gpd.read_file(g, layer="weed_patches")) > 0)

    # single detection -> at least one cell
    write_seg_json(os.path.join(d, "one.json"), [(names[2], 2000, 1500)])
    one, _ = cells(run(d, "one", os.path.join(d, "one.json")))
    check("single detection gives at least one cell", len(one) >= 1 and one.detection_count.sum() == 1,
          f"{len(one)} cell(s)")

print(f"\n{sum(results)}/{len(results)} checks passed")
sys.exit(0 if all(results) else 1)
