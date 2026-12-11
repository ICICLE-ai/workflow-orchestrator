#!/usr/bin/env python3
"""Checks for generate_geopackage.py v2 against v1 (synthetic images).

Run: python tests/test_generate_geopackage.py
v1_generate_geopackage.py is the v1 script, kept as the reference for the
compatibility checks. v2's defaults are v1 behaviour, so the v2-feature cases
pass V2 (--geolocation auto --boundary-mode auto) explicitly. The DEM case is
skipped without rasterio, which the container does not ship.
"""
import csv
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile

import geopandas as gpd
from PIL import Image
from pyproj import Geod

HERE = os.path.dirname(os.path.abspath(__file__))
NEW = os.path.join(os.path.dirname(HERE), "generate_geopackage.py")
OLD = os.path.join(HERE, "v1_generate_geopackage.py")
V2 = ["--geolocation", "auto", "--boundary-mode", "auto"]
GEOD = Geod(ellps="WGS84")
LAT0, LON0 = 40.00916, -83.01586
W, H = 4000, 3000
results = []


def dms(x):
    x = abs(x)
    d = int(x)
    m = int((x - d) * 60)
    return (float(d), float(m), (x - d - m / 60) * 3600)


def make_image(path, lat=LAT0, lon=LON0, heading=None, focal=True, xmp=None, size=(W, H)):
    img = Image.new("RGB", size, (60, 120, 40))
    ex = Image.Exif()
    if lat is not None:
        gps = {1: "N" if lat >= 0 else "S", 2: dms(lat), 3: "E" if lon >= 0 else "W", 4: dms(lon)}
        if heading is not None:
            gps[17] = float(heading)
        ex[0x8825] = gps
    if focal:  # 10 mm at 300 px/mm -> fx = fy = 3000 px
        ex[0x8769] = {0x920A: 10.0, 0xA20E: 300.0, 0xA20F: 300.0, 0xA210: 4}
    kw = {"exif": ex}
    if xmp:
        attrs = " ".join(f'{k}="{v}"' for k, v in xmp.items())
        kw["xmp"] = (f'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF><rdf:Description {attrs}/>'
                     f"</rdf:RDF></x:xmpmeta>").encode()
    img.save(path, **kw)


def write_json(path, dets):
    with open(path, "w") as fh:
        json.dump({"annotations": [{"image_path": n, "class": "weed", "bounding_box": b, "score": 0.9}
                                   for n, b in dets]}, fh)


def run(script, args):
    r = subprocess.run([sys.executable, script] + args, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout, r.stderr)
        raise RuntimeError(f"{os.path.basename(script)} failed")
    return r


def offset(pt):
    az, _, d = GEOD.inv(LON0, LAT0, pt.x, pt.y)
    return d, az % 360


def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print(f"{'PASS' if cond else 'FAIL'}  {name}  {detail}")


def box_at(u, v, r=10):
    return [u - r, v - r, u + r, v + r]


def case_dir():
    d = tempfile.mkdtemp(prefix="gpkg_")
    os.makedirs(os.path.join(d, "img"))
    return d


def report(d):
    with open(os.path.join(d, "out", "geolocation_report.csv")) as fh:
        return {r["image"]: r for r in csv.DictReader(fh)}


# 1. backward compatibility: GPS + heading only -> footprint model, same points as v1
d = case_dir()
names = []
for i in range(4):
    n = f"img{i}.jpg"
    lat = LAT0 + i * 0.00005
    make_image(os.path.join(d, "img", n), lat=lat, heading=30 * i, focal=False)
    names.append(n)
dets = [(n, box_at(u, v)) for n in names for (u, v) in ((500, 400), (2000, 1500), (3700, 2800))]
write_json(os.path.join(d, "det.json"), dets)
common = ["--json", os.path.join(d, "det.json"), "--imagedir", os.path.join(d, "img"),
          "--fov-width-ft", "29", "--fov-height-ft", "22", "--gps-offset-x-ft", "1.5"]
run(OLD, common + ["--outdir", os.path.join(d, "old")])
run(NEW, common + ["--outdir", os.path.join(d, "out")])
old = gpd.read_file(os.path.join(d, "old", "output.gpkg"), layer="detections")
new = gpd.read_file(os.path.join(d, "out", "output.gpkg"), layer="detections")
old_s = old.sort_values(["source_img"]).reset_index(drop=True)
new_s = new.sort_values(["source_img"]).reset_index(drop=True)
diffs = [GEOD.inv(a.x, a.y, b.x, b.y)[2] for a, b in zip(old_s.geometry, new_s.geometry)]
check("v1 compat: same number of detections", len(old) == len(new), f"{len(old)} vs {len(new)}")
check("v1 compat: positions within 5 cm of v1 (v1 flat-earth error)", max(diffs) < 0.05, f"max diff {max(diffs)*1000:.1f} mm")
# which one is right? image 0 has heading 0: pixel (3700, 2800) -> E = (0.925-0.5)*29 ft + 1.5 ft, N = (0.5-0.9333)*22 ft
E = ((3700 / W - 0.5) * 29 + 1.5) * 0.3048
N = ((0.5 - 2800 / H) * 22) * 0.3048
true_d = math.hypot(E, N)
def err(gdf):
    p = gdf[gdf.source_img == "img0.jpg"].geometry
    p = [q for q in p if GEOD.inv(LON0, LAT0, q.x, q.y)[2] > 4.5][0]
    az, _, dist = GEOD.inv(LON0, LAT0, p.x, p.y)
    ex, ny = dist * math.sin(math.radians(az)), dist * math.cos(math.radians(az))
    return math.hypot(ex - E, ny - N)
e_old, e_new = err(old), err(new)
check("v2 places the point where the footprint model says (v1 does not)", e_new < 0.001 and e_old > e_new,
      f"error v1 {e_old*1000:.1f} mm, v2 {e_new*1000:.2f} mm (true offset {true_d:.3f} m)")
layers = set(gpd.list_layers(os.path.join(d, "out", "output.gpkg"))["name"])
check("v1 layers still present", {"detections", "spray_zones", "farm_boundary"} <= layers, str(sorted(layers)))
sz = gpd.read_file(os.path.join(d, "out", "output.gpkg"), layer="spray_zones")
check("v1 spray_zones columns kept", {"cell_id", "detection_count", "spray_decision"} <= set(sz.columns))
check("every detection counted in a cell", sz.detection_count.sum() == len(new), f"{sz.detection_count.sum()}")
check("report: footprint method + yaw from EXIF", all(r["method"] == "footprint" and
      r["yaw_source"] == "exif:GPSImgDirection" for r in report(d).values()))
fb = gpd.read_file(os.path.join(d, "out", "output.gpkg"), layer="farm_boundary")
check("v1 defaults: boundary is the detections hull", fb.source[0] == "detections_convex_hull", fb.source[0])
shutil.rmtree(d)

# 1b. v1 defaults on an image that COULD ray-cast (DJI XMP): still the footprint model
d = case_dir()
make_image(os.path.join(d, "img", "dji.jpg"), heading=0,
           xmp={"drone-dji:GimbalYawDegree": "+90.0", "drone-dji:GimbalPitchDegree": "-90.0",
                "drone-dji:RelativeAltitude": "+30.0", "drone-dji:CalibratedFocalLength": "3000"})
write_json(os.path.join(d, "det.json"), [("dji.jpg", box_at(2000, 1200))])
common = ["--json", os.path.join(d, "det.json"), "--imagedir", os.path.join(d, "img"),
          "--fov-width-ft", "29", "--fov-height-ft", "22"]
run(OLD, common + ["--outdir", os.path.join(d, "old")])
run(NEW, common + ["--outdir", os.path.join(d, "out")])
r = report(d)["dji.jpg"]
check("v1 defaults: XMP image still uses the footprint model", r["method"] == "footprint", r["method"])
a = gpd.read_file(os.path.join(d, "old", "output.gpkg"), layer="detections").geometry[0]
b = gpd.read_file(os.path.join(d, "out", "output.gpkg"), layer="detections").geometry[0]
dd = GEOD.inv(a.x, a.y, b.x, b.y)[2]
check("v1 defaults: XMP image lands where v1 put it", dd < 0.05, f"{dd*1000:.1f} mm")
shutil.rmtree(d)

# 2. ray model, Parrot/Pix4D XMP, nadir: 300 px right of centre at 30 m, f=3000 px -> 3 m east
d = case_dir()
make_image(os.path.join(d, "img", "a.jpg"),
           xmp={"Camera:Yaw": 0, "Camera:Pitch": 0, "Camera:Roll": 0, "Camera:AboveGroundAltitude": 30})
write_json(os.path.join(d, "det.json"), [("a.jpg", box_at(2300, 1500)), ("a.jpg", box_at(2000, 1200))])
run(NEW, ["--json", os.path.join(d, "det.json"), "--imagedir", os.path.join(d, "img"),
          "--outdir", os.path.join(d, "out")] + V2)
pts = gpd.read_file(os.path.join(d, "out", "output.gpkg"), layer="detections")
(d1, a1), (d2, a2) = offset(pts.geometry[0]), offset(pts.geometry[1])
check("ray nadir: right of centre -> 3.00 m east", abs(d1 - 3) < 0.005 and abs(a1 - 90) < 0.1, f"{d1:.4f} m @ {a1:.2f}")
check("ray nadir: above centre -> 3.00 m north", abs(d2 - 3) < 0.005 and (a2 < 0.1 or a2 > 359.9), f"{d2:.4f} m @ {a2:.2f}")
fp = gpd.read_file(os.path.join(d, "out", "output.gpkg"), layer="image_footprints")
check("footprint area = (4000/3000*30) x (3000/3000*30) = 1200 m2",
      abs(fp.area_m2[0] - 1200) < 2, f"{fp.area_m2[0]:.1f} m2")
shutil.rmtree(d)

# 3. DJI XMP: gimbal pitch -90 (nadir), yaw 90, calibrated focal 3000 px; image top -> east
d = case_dir()
make_image(os.path.join(d, "img", "dji.jpg"), focal=False,
           xmp={"drone-dji:GimbalYawDegree": "+90.0", "drone-dji:GimbalPitchDegree": "-90.0",
                "drone-dji:GimbalRollDegree": "0", "drone-dji:RelativeAltitude": "+30.0",
                "drone-dji:CalibratedFocalLength": "3000"})
write_json(os.path.join(d, "det.json"), [("dji.jpg", box_at(2000, 1200))])
run(NEW, ["--json", os.path.join(d, "det.json"), "--imagedir", os.path.join(d, "img"),
          "--outdir", os.path.join(d, "out")] + V2)
p = gpd.read_file(os.path.join(d, "out", "output.gpkg"), layer="detections").geometry[0]
dd, aa = offset(p)
check("DJI yaw 90: image top points east", abs(dd - 3) < 0.005 and abs(aa - 90) < 0.1, f"{dd:.4f} m @ {aa:.2f}")
r = report(d)["dji.jpg"]
check("DJI pitch converted to nadir-zero", abs(float(r["pitch"])) < 1e-6, r["pitch_source"])
shutil.rmtree(d)

# 4. oblique: pitch 10 deg from nadir, centre pixel -> 30*tan(10) = 5.290 m north
d = case_dir()
make_image(os.path.join(d, "img", "t.jpg"),
           xmp={"Camera:Yaw": 0, "Camera:Pitch": 10, "Camera:Roll": 0, "Camera:AboveGroundAltitude": 30})
write_json(os.path.join(d, "det.json"), [("t.jpg", box_at(2000, 1500))])
run(NEW, ["--json", os.path.join(d, "det.json"), "--imagedir", os.path.join(d, "img"),
          "--outdir", os.path.join(d, "out")] + V2)
dd, aa = offset(gpd.read_file(os.path.join(d, "out", "output.gpkg"), layer="detections").geometry[0])
exp = 30 * math.tan(math.radians(10))
check("pitch 10 deg: centre lands 5.290 m north", abs(dd - exp) < 0.005 and (aa < 0.1 or aa > 359.9), f"{dd:.4f} m @ {aa:.2f}")
shutil.rmtree(d)

# 5. CSV only (no image files): same answer as case 2
d = case_dir()
with open(os.path.join(d, "meta.csv"), "w", newline="") as fh:
    w = csv.writer(fh)
    w.writerow(["filename", "latitude", "longitude", "relative_altitude", "yaw", "fx", "width", "height"])
    w.writerow(["c.jpg", LAT0, LON0, 30, 0, 3000, W, H])
write_json(os.path.join(d, "det.json"), [("c.jpg", box_at(2300, 1500))])
run(NEW, ["--json", os.path.join(d, "det.json"), "--metadata-csv", os.path.join(d, "meta.csv"),
          "--outdir", os.path.join(d, "out")] + V2)
dd, aa = offset(gpd.read_file(os.path.join(d, "out", "output.gpkg"), layer="detections").geometry[0])
check("CSV metadata only (no images): 3.00 m east", abs(dd - 3) < 0.005 and abs(aa - 90) < 0.1, f"{dd:.4f} m @ {aa:.2f}")
r = report(d)["c.jpg"]
check("report names CSV as source", r["agl_source"].startswith("csv:") and r["fx_source"].startswith("csv:"),
      f"agl<-{r['agl_source']}, fx<-{r['fx_source']}")
shutil.rmtree(d)

# 6. CSV overrides EXIF; GPS from images, AGL and yaw from CSV
d = case_dir()
make_image(os.path.join(d, "img", "m.jpg"), heading=0)  # EXIF heading 0, focal 3000 px
with open(os.path.join(d, "meta.csv"), "w", newline="") as fh:
    fh.write("image,agl,heading\nm.jpg,30,90\n")
write_json(os.path.join(d, "det.json"), [("m.jpg", box_at(2000, 1200))])
run(NEW, ["--json", os.path.join(d, "det.json"), "--imagedir", os.path.join(d, "img"),
          "--metadata-csv", os.path.join(d, "meta.csv"), "--outdir", os.path.join(d, "out")] + V2)
dd, aa = offset(gpd.read_file(os.path.join(d, "out", "output.gpkg"), layer="detections").geometry[0])
check("CSV yaw overrides EXIF heading; image + CSV merged", abs(dd - 3) < 0.005 and abs(aa - 90) < 0.1, f"{dd:.4f} m @ {aa:.2f}")
shutil.rmtree(d)

# 7. filename metadata + yaw from track (flight heading east)
d = case_dir()
rows = []
for i in range(5):
    lon = LON0 + i * 0.0001
    n = f"DJI_20240602_1015{i:02d}_{LAT0:.6f}_{lon:.6f}_20.0.jpg"
    make_image(os.path.join(d, "img", n), lat=None, focal=True)
    rows.append(n)
write_json(os.path.join(d, "det.json"), [(rows[2], box_at(2000, 1200))])
run(NEW, ["--json", os.path.join(d, "det.json"), "--imagedir", os.path.join(d, "img"),
          "--outdir", os.path.join(d, "out")] + V2 + [
          "--filename-regex", r"_(?P<timestamp>\d{8}_\d{6})_(?P<lat>-?\d+\.\d+)_(?P<lon>-?\d+\.\d+)_(?P<agl>\d+\.\d+)",
          "--filename-timestamp-format", "%Y%m%d_%H%M%S", "--yaw-from-track"])
r = report(d)[rows[2]]
check("yaw from track ~ 90 (flying east)", abs(float(r["yaw"]) - 90) < 0.5, f"{r['yaw']} <- {r['yaw_source']}")
pt = gpd.read_file(os.path.join(d, "out", "output.gpkg"), layer="detections").geometry[0]
lon_c = LON0 + 2 * 0.0001
_, _, dd = GEOD.inv(lon_c, LAT0, pt.x, pt.y)
check("filename position + AGL 20 m: 300 px up = 2.00 m", abs(dd - 2) < 0.01, f"{dd:.4f} m")
shutil.rmtree(d)

# 8. spray / no-spray / boundary from a boundary file
d = case_dir()
make_image(os.path.join(d, "img", "b.jpg"),
           xmp={"Camera:Yaw": 0, "Camera:Pitch": 0, "Camera:Roll": 0, "Camera:AboveGroundAltitude": 30})
write_json(os.path.join(d, "det.json"), [("b.jpg", box_at(600, 600)), ("b.jpg", box_at(3500, 2600))])
bnd = gpd.GeoSeries.from_xy([LON0], [LAT0], crs="EPSG:4326").to_crs(32617).buffer(40, cap_style=3).to_crs(4326)
gpd.GeoDataFrame(geometry=bnd).to_file(os.path.join(d, "field.geojson"), driver="GeoJSON")
run(NEW, ["--json", os.path.join(d, "det.json"), "--imagedir", os.path.join(d, "img"),
          "--outdir", os.path.join(d, "out"), "--boundary-file", os.path.join(d, "field.geojson"),
          "--grid-width", "15", "--grid-height", "15", "--geolocation", "auto"])
g = os.path.join(d, "out", "output.gpkg")
b = gpd.read_file(g, layer="farm_boundary")
s = gpd.read_file(g, layer="spray_area")
ns = gpd.read_file(g, layer="no_spray_area")
check("boundary from file", b.source[0] == "file", f"{b.area_m2[0]:.0f} m2")
check("spray + no-spray = boundary", abs(s.area_m2.sum() + ns.area_m2.sum() - b.area_m2[0]) < 1,
      f"{s.area_m2.sum():.1f} + {ns.area_m2.sum():.1f} vs {b.area_m2[0]:.1f}")
check("two sprayed cells", int(s.cell_count.sum()) == 2, f"{int(s.cell_count.sum())}")
shutil.rmtree(d)

# 9. DEM: ground rising 0.1 m per m to the east; ray 300 px right at 30 m AGL
try:
    import rasterio
except ImportError:
    rasterio = None
    print("SKIP  DEM case (rasterio not installed)")
if rasterio is not None:
    import numpy as np
    d = case_dir()
    from rasterio.transform import from_origin
    from pyproj import Transformer
    make_image(os.path.join(d, "img", "dem.jpg"),
               xmp={"Camera:Yaw": 0, "Camera:Pitch": 0, "Camera:Roll": 0, "Camera:AboveGroundAltitude": 30})
    x0, y0 = Transformer.from_crs(4326, 32617, always_xy=True).transform(LON0, LAT0)
    xs = np.arange(-50, 50, 0.5)
    z = np.tile(200 + 0.1 * (xs + 0.25), (200, 1)).astype("float32")
    with rasterio.open(os.path.join(d, "dem.tif"), "w", driver="GTiff", width=200, height=200, count=1,
                       dtype="float32", crs="EPSG:32617", transform=from_origin(x0 - 50, y0 + 50, 0.5, 0.5)) as ds:
        ds.write(z, 1)
    write_json(os.path.join(d, "det.json"), [("dem.jpg", box_at(2300, 1500))])
    run(NEW, ["--json", os.path.join(d, "det.json"), "--imagedir", os.path.join(d, "img"),
              "--outdir", os.path.join(d, "out"), "--dem", os.path.join(d, "dem.tif")] + V2)
    dd, aa = offset(gpd.read_file(os.path.join(d, "out", "output.gpkg"), layer="detections").geometry[0])
    exp = 30 * 0.1 / (1 + 0.1 * 0.1)  # E = h*k/(1 + s*k), k = 0.1 (ray slope), s = 0.1
    check("DEM: rising ground shortens the ray (2.970 m, not 3)", abs(dd - exp) < 0.01, f"{dd:.4f} m vs {exp:.4f}")
    shutil.rmtree(d)

# 10. missing camera data -> footprint fallback, explained in the report
d = case_dir()
make_image(os.path.join(d, "img", "f.jpg"), focal=False)
write_json(os.path.join(d, "det.json"), [("f.jpg", box_at(2000, 1500))])
run(NEW, ["--json", os.path.join(d, "det.json"), "--imagedir", os.path.join(d, "img"),
          "--outdir", os.path.join(d, "out")] + V2)
r = report(d)["f.jpg"]
check("no AGL/intrinsics -> footprint, with reason", r["method"] == "footprint" and "missing for ray" in r["notes"],
      r["notes"])
check("assumed yaw is labelled, not silent", r["yaw_source"].startswith("assumed"), r["yaw_source"])
shutil.rmtree(d)

# 11. application rates: per-cell rate and volume, legend table, totals, input checks
d = case_dir()
make_image(os.path.join(d, "img", "r.jpg"),
           xmp={"Camera:Yaw": 0, "Camera:Pitch": 0, "Camera:Roll": 0, "Camera:AboveGroundAltitude": 30})
write_json(os.path.join(d, "det.json"), [("r.jpg", box_at(600, 600)), ("r.jpg", box_at(610, 610)),
                                         ("r.jpg", box_at(3500, 2600))])
bnd = gpd.GeoSeries.from_xy([LON0], [LAT0], crs="EPSG:4326").to_crs(32617).buffer(40, cap_style=3).to_crs(4326)
gpd.GeoDataFrame(geometry=bnd).to_file(os.path.join(d, "field.geojson"), driver="GeoJSON")
base = ["--json", os.path.join(d, "det.json"), "--imagedir", os.path.join(d, "img"),
        "--boundary-file", os.path.join(d, "field.geojson"), "--grid-width", "15", "--grid-height", "15",
        "--geolocation", "auto", "--spray-mode", "custom", "--spray-levels", "Low", "High",
        "--spray-thresholds", "1", "2"]
out_plain = os.path.join(d, "plain")
run(NEW, base + ["--outdir", out_plain])
sz0 = gpd.read_file(os.path.join(out_plain, "output.gpkg"), layer="spray_zones")
check("no rates given: no rate columns (unchanged schema)",
      not ({"rate", "volume", "rate_fraction"} & set(sz0.columns)), str(sorted(sz0.columns)))

out_abs = os.path.join(d, "abs")
res = run(NEW, base + ["--outdir", out_abs, "--spray-rates", "1", "5", "--rate-mode", "absolute",
                       "--rate-unit", "gal/acre"])
g = os.path.join(out_abs, "output.gpkg")
sz = gpd.read_file(g, layer="spray_zones")
sa = gpd.read_file(g, layer="spray_area")
by = {r.spray_decision: r for r in sz.itertuples()}
hi = sz[sz.spray_decision == "High"]
lo = sz[sz.spray_decision == "Low"]
check("rates: one High and one Low cell", len(hi) == 1 and len(lo) == 1, f"High {len(hi)}, Low {len(lo)}")
check("rates: High = 5, Low = 1, No = 0 gal/acre",
      set(hi.rate) == {5} and set(lo.rate) == {1} and set(sz[sz.spray_decision == "No"].rate) == {0})
exp_vol = float((sz.rate * sz.to_crs(32617).area / 4046.8564224).sum())
check("rates: volume = rate x area (gal)", abs(sz.volume.sum() - exp_vol) < 1e-3, f"{sz.volume.sum():.4f} vs {exp_vol:.4f}")
check("rates: label rate defaults to the highest rate (rate_fraction High = 1)", set(hi.rate_fraction) == {1.0})
check("rates: spray_area carries rate and volume",
      {"rate", "volume"} <= set(sa.columns) and abs(sa.volume.sum() - sz.volume.sum()) < 1e-3)
check("rates: total volume and saving printed", "spray volume" in res.stdout and "% saved" in res.stdout,
      [ln.strip() for ln in res.stdout.splitlines() if "volume" in ln or "saved" in ln][:2])
leg = gpd.read_file(g, layer="spray_legend")
check("spray_legend table: No, Low, High with rates",
      list(leg.spray_decision) == ["No", "Low", "High"] and list(leg.rate) == [0, 1, 5], str(list(leg.spray_decision)))

out_frac = os.path.join(d, "frac")
run(NEW, base + ["--outdir", out_frac, "--spray-rates", "0.2", "1", "--label-rate", "5"])
szf = gpd.read_file(os.path.join(out_frac, "output.gpkg"), layer="spray_zones")
check("fraction mode: 0.2 x 5 = 1, 1 x 5 = 5", set(szf[szf.spray_decision == "Low"].rate) == {1}
      and set(szf[szf.spray_decision == "High"].rate) == {5})


def refused(extra):
    r = subprocess.run([sys.executable, NEW] + base + ["--outdir", os.path.join(d, "bad")] + extra,
                       capture_output=True, text=True)
    return r.returncode != 0


check("refused: rates count differs from levels", refused(["--spray-rates", "1"]))
check("refused: absolute mode without rates", refused(["--rate-mode", "absolute"]))
bad_th = [a if a not in ("1", "2") else {"1": "3", "2": "2"}[a] for a in base]
r = subprocess.run([sys.executable, NEW] + bad_th + ["--outdir", os.path.join(d, "bad2"), "--spray-rates", "1", "5"],
                   capture_output=True, text=True)
check("refused: thresholds not increasing with rates", r.returncode != 0)
r = subprocess.run([sys.executable, NEW] + bad_th + ["--outdir", os.path.join(d, "bad3")], capture_output=True, text=True)
check("old templates: non-increasing thresholds without rates still run (warning)", r.returncode == 0)
shutil.rmtree(d)

failed = [n for n, ok, _ in results if not ok]
print(f"\n{len(results) - len(failed)}/{len(results)} checks passed")
sys.exit(1 if failed else 0)
