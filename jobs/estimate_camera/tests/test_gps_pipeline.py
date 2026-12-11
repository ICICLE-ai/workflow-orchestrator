#!/usr/bin/env python3
"""
End-to-end check with known ground truth:
  synthetic textured field with weed patches at known positions
  -> rendered drone frames (nadir, 20 m AGL, known focal length and yaw, GPS noise)
  -> predictions = the patches as seen in each frame (workflow JSON)
  -> estimate_camera_from_overlap.py (fx, yaw)
  -> generate_geopackage.py --spray-metric area
  -> mapped patches compared with the truth (IoU on the ground, centroid error)
"""
import csv
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta

import cv2
import geopandas as gpd
import numpy as np
from pyproj import Geod
from shapely.geometry import Polygon
from shapely.ops import unary_union

HERE = os.path.dirname(os.path.abspath(__file__))
# repo layout: jobs/estimate_camera/tests -> jobs/estimate_camera, jobs/generate_geopackage
EST = os.path.join(HERE, "..", "estimate_camera_from_overlap.py")
GPKG = os.path.join(HERE, "..", "..", "generate_geopackage", "generate_geopackage.py")
GEOD = Geod(ellps="WGS84")
LAT0, LON0 = 10.3040603, 105.2619317          # An Giang, as in the dataset
RES = 0.02                                     # texture: m per pixel
FIELD_W, FIELD_H = 110.0, 90.0                 # m (east, north), origin = south-west corner
W, H, FX, AGL = 1280, 960, 1000.0, 20.0        # frames; GSD = 2 cm/px
rng = np.random.default_rng(7)
results = []


def check(name, cond, detail=""):
    results.append(bool(cond))
    print(f"{'PASS' if cond else 'FAIL'}  {name}  {detail}")


def en_to_lonlat(e, n):
    d = math.hypot(e, n)
    if d == 0:
        return LON0, LAT0
    lon, lat, _ = GEOD.fwd(LON0, LAT0, math.degrees(math.atan2(e, n)), d)
    return lon, lat


def make_field():
    tw, th = int(FIELD_W / RES), int(FIELD_H / RES)
    tex = np.zeros((th, tw), np.float32)
    for scale, amp in ((400, 60), (80, 50), (16, 40), (3, 35)):
        small = rng.random((th // scale + 2, tw // scale + 2)).astype(np.float32)
        tex += amp * cv2.resize(small, (tw, th), interpolation=cv2.INTER_CUBIC)
    tex = cv2.normalize(tex, None, 30, 220, cv2.NORM_MINMAX).astype(np.uint8)
    img = cv2.merge([tex // 2, tex, tex // 3])
    mask = np.zeros((th, tw), np.uint8)
    patches = []
    for _ in range(9):
        ce, cn = rng.uniform(25, FIELD_W - 25), rng.uniform(25, FIELD_H - 25)
        k = rng.integers(7, 12)
        ang = np.sort(rng.uniform(0, 2 * np.pi, k))
        rad = rng.uniform(1.0, 3.5, k)
        en = [(ce + r * math.cos(a), cn + r * math.sin(a)) for a, r in zip(ang, rad)]
        patches.append(Polygon(en))
        px = np.array([[e / RES, (FIELD_H - n) / RES] for e, n in en], np.int32)
        cv2.fillPoly(mask, [px], 255)
    img[mask > 0] = (40, 200, 230)
    return img, mask, unary_union(patches)


def render(img, mask, ce, cn, yaw):
    """Nadir pinhole frame at (ce, cn) [m], image top towards bearing yaw."""
    g = AGL / FX
    t = np.array([math.sin(math.radians(yaw)), math.cos(math.radians(yaw))])   # image top
    r = np.array([math.cos(math.radians(yaw)), -math.sin(math.radians(yaw))])  # image right
    u, v = np.meshgrid(np.arange(W, dtype=np.float32) - W / 2 + 0.5, np.arange(H, dtype=np.float32) - H / 2 + 0.5)
    e = ce + (u * r[0] - v * t[0]) * g
    n = cn + (u * r[1] - v * t[1]) * g
    mx, my = (e / RES).astype(np.float32), ((FIELD_H - n) / RES).astype(np.float32)
    frame = cv2.remap(img, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
    fmask = cv2.remap(mask, mx, my, cv2.INTER_NEAREST, borderValue=0)
    return frame, fmask


def flight():
    """Two lawnmower passes, heading 30 deg out and 210 deg back, 3.5 m between frames."""
    shots, heading = [], 30.0
    t_hat = np.array([math.sin(math.radians(heading)), math.cos(math.radians(heading))])
    s_hat = np.array([math.cos(math.radians(heading)), -math.sin(math.radians(heading))])
    start = np.array([30.0, 18.0])
    for line, off in enumerate((0.0, 14.0)):
        steps = np.arange(0, 62, 3.5)
        if line == 1:
            steps = steps[::-1]
        for s in steps:
            p = start + t_hat * s + s_hat * off
            shots.append((p[0], p[1], heading if line == 0 else (heading + 180) % 360))
    return shots


def run(script, args):
    r = subprocess.run([sys.executable, script] + args, capture_output=True, text=True)
    if r.returncode:
        print(r.stdout, r.stderr)
        raise SystemExit(f"{os.path.basename(script)} failed")
    return r.stdout


tmp = tempfile.mkdtemp(prefix="gps_")
imgdir = os.path.join(tmp, "images")
os.makedirs(imgdir)
field, fmask, truth_en = make_field()
shots = flight()
t0 = datetime(2025, 1, 15, 8, 30, 0)
meta, ann, true_yaw = [], {}, {}
for i, (ce, cn, yaw) in enumerate(shots):
    frame, m = render(field, fmask, ce, cn, yaw)
    ge, gn = ce + rng.normal(0, 0.15), cn + rng.normal(0, 0.15)     # GPS noise
    lon, lat = en_to_lonlat(ge, gn)
    agl = AGL + rng.normal(0, 0.05)
    name = f"DJI_DateTime_2025_01_15_08_30_{i + 100:04d}_lat_{lat:.7f}_lon_{lon:.7f}_alt_{agl:.3f}m.jpg"
    cv2.imwrite(os.path.join(imgdir, name), frame, [cv2.IMWRITE_JPEG_QUALITY, 92])
    meta.append([name, f"{lat:.7f}", f"{lon:.7f}", f"{agl:.3f}", W, H, (t0 + timedelta(seconds=2 * i)).isoformat()])
    true_yaw[name] = yaw
    cs, _ = cv2.findContours(m, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    ann[name] = [{"id": f"{i}-{k}", "label": "weedy_rice", "score": 0.9,
                  "points": [{"x": float(x), "y": float(y)} for x, y in c.reshape(-1, 2)]}
                 for k, c in enumerate(cs) if cv2.contourArea(c) > 50]
with open(os.path.join(tmp, "geo_metadata.csv"), "w", newline="") as fh:
    w = csv.writer(fh)
    w.writerow(["filename", "latitude", "longitude", "agl", "width", "height", "timestamp"])
    w.writerows(meta)
json.dump({"annotation_type": "segmentation", "annotations": ann}, open(os.path.join(tmp, "pred.json"), "w"))
print(f"{len(shots)} frames, {sum(len(v) for v in ann.values())} patch polygons")

# 1. camera estimation
out = run(EST, ["--metadata", os.path.join(tmp, "geo_metadata.csv"), "--images", imgdir,
                "--out", os.path.join(tmp, "geo_cam.csv")])
print(out)
rows = list(csv.DictReader(open(os.path.join(tmp, "geo_cam.csv"))))
fx_est = float(rows[0]["fx"])
check("focal length within 2 % of truth (1000 px)", abs(fx_est - FX) / FX < 0.02, f"{fx_est:.1f} px")
yerr = [abs((float(r["yaw"]) - true_yaw[r["filename"]] + 180) % 360 - 180) for r in rows if r.get("yaw")]
check("yaw within 3 deg for every image, both flight directions", max(yerr) < 3.0,
      f"median {np.median(yerr):.2f}, max {max(yerr):.2f} deg, {len(yerr)}/{len(rows)} images")


def mapped(extra, tag):
    od = os.path.join(tmp, tag)
    # The repo's generate_geopackage.py defaults to the v1 footprint model; the
    # estimated camera (fx, yaw) is used by the ray model, so ask for it.
    run(GPKG, ["--json", os.path.join(tmp, "pred.json"), "--imagedir", imgdir, "--outdir", od,
               "--class-filter", "all", "--spray-metric", "area", "--grid-width", "16.4", "--grid-height", "16.4",
               "--geolocation", "auto", "--boundary-mode", "auto"]
        + extra)
    g = os.path.join(od, "output.gpkg")
    patches = gpd.read_file(g, layer="weed_patches")
    utm = patches.estimate_utm_crs()
    truth = gpd.GeoSeries([Polygon([en_to_lonlat(e, n) for e, n in p.exterior.coords])
                           for p in getattr(truth_en, "geoms", [truth_en])], crs=4326).to_crs(utm).union_all()
    mp = patches.to_crs(utm).union_all()
    seen = gpd.read_file(g, layer="image_footprints").to_crs(utm).union_all()
    t_seen = truth.intersection(seen)
    iou = mp.intersection(t_seen).area / mp.union(t_seen).area
    offs = []
    for tp in getattr(t_seen, "geoms", [t_seen]):
        near = [q for q in getattr(mp, "geoms", [mp]) if q.intersects(tp.buffer(3))]
        if near:
            offs.append(unary_union(near).centroid.distance(tp.centroid))
    return iou, (np.median(offs) if offs else float("nan")), g


iou, off, g = mapped(["--metadata-csv", os.path.join(tmp, "geo_cam.csv")], "full")
check("mapped patches overlap truth (IoU >= 0.85)", iou >= 0.85, f"IoU {iou:.3f}, centroid offset {off:.2f} m")
check("patch centres within 0.5 m", off < 0.5, f"{off:.2f} m")
layers = set(gpd.list_layers(g)["name"])
check("layers written", {"weed_patches", "detection_polygons", "spray_zones", "spray_area", "no_spray_area"} <= layers)
sz = gpd.read_file(g, layer="spray_zones")
check("cells carry weed_area_m2 / weed_fraction", {"weed_area_m2", "weed_fraction"} <= set(sz.columns),
      f"{(sz.spray_decision == 'Yes').sum()} of {len(sz)} cells sprayed")

# 2. same data without the estimated camera values (what you get from the filename alone)
iou0, off0, _ = mapped(["--metadata-csv", os.path.join(tmp, "geo_metadata.csv"), "--yaw-from-track",
                        "--fov-width-ft", str(W * AGL / FX / 0.3048 * 1.15),
                        "--fov-height-ft", str(H * AGL / FX / 0.3048 * 1.15)], "baseline")
check("estimated camera beats track-yaw + 15 %-off footprint", iou > iou0,
      f"IoU {iou:.3f} vs {iou0:.3f}; offset {off:.2f} vs {off0:.2f} m")
iou00, off00, _ = mapped(["--metadata-csv", os.path.join(tmp, "geo_metadata.csv")], "noyaw")
print(f"INFO  no yaw, default 29x22 ft footprint: IoU {iou00:.3f}, offset {off00:.2f} m")

shutil.rmtree(tmp)
print(f"\n{sum(results)}/{len(results)} checks passed")
sys.exit(0 if all(results) else 1)
