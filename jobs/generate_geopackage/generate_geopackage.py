#!/usr/bin/env python3
"""
generate_geopackage.py  (v2 -- backward compatible with v1)

Converts drone detection results (JSON) + per-image camera metadata into a
GeoPackage. Same CLI, same input JSON and the same three v1 layers as before;
the geolocation internals are replaced and new layers are added.

DEFAULTS ARE v1 BEHAVIOUR. A v1 command line reproduces its v1 map (apart from
v1's small flat-earth position error, which is corrected): --geolocation and
--boundary-mode default to footprint and detections (file, when --boundary-file
is given). The v2 models are opt-in:
  --geolocation auto --boundary-mode auto

LAYERS (all EPSG:4326)
  detections      Point    source_img, score            (+ class, method)
  spray_zones     Polygon  cell_id, detection_count, spray_decision (+ area_m2)
  farm_boundary   Polygon  name                          (+ source, area_m2)
  spray_area      Polygon  NEW: dissolved cells to spray, one row per decision
  no_spray_area   Polygon  NEW: boundary minus spray area
  image_footprints Polygon NEW: ground outline of every image
  spray_legend    (table)  NEW: one row per spray decision: threshold, rate, cells, volume

RATES (optional): --spray-rates with --rate-mode fraction (shares of --label-rate)
or absolute (in --rate-unit) add rate_fraction, rate, volume, rate_unit to
spray_zones and rate, volume to spray_area, and print the total volume and the
saving against blanket spraying at --label-rate. Without them nothing changes.
  e.g. --spray-metric area --spray-mode custom --spray-levels Low Medium High
       --spray-thresholds 0.01 25 50 --spray-rates 1 3 5 --rate-mode absolute

plus <outdir>/geolocation_report.csv: per image, which value was used for every
geometry field and where it came from (CSV / XMP / EXIF / filename / track /
CLI default / assumed). Nothing missing is silently turned into zero.

GEOLOCATION
  ray        (new, used when the metadata allows it) -- pixel -> camera ray ->
             rotate by yaw/pitch/roll -> intersect flat ground (or a DEM) ->
             WGS84 via a geodesic. Needs: position, height above ground (AGL)
             and camera intrinsics. Yaw/pitch/roll are optional (missing ->
             yaw 0, nadir; recorded as "assumed").
  footprint  (v1 model) -- fixed ground footprint (--fov-width-ft/--fov-height-ft)
             rotated by yaw. Used when AGL or intrinsics are missing.
  --geolocation footprint (default, v1) always uses the footprint model;
  auto picks ray when possible, else footprint; ray skips images it can't ray-cast.

METADATA SOURCES (first that has a value wins, per field; XMP is left out by
default with --geolocation footprint, as v1 read yaw from EXIF only)
  --metadata-csv   one row per image (see CSV COLUMNS below)
  XMP              Pix4D/Parrot Camera:Yaw/Pitch/Roll/AboveGroundAltitude
                   (0,0,0 = nadir, image top north);
                   DJI drone-dji:Gimbal{Yaw,Pitch,Roll}Degree (pitch -90 = nadir),
                   RelativeAltitude, CalibratedFocalLength/OpticalCenter
  EXIF             GPS lat/lon, GPSImgDirection, FocalLength, FocalPlane*Resolution,
                   FocalLengthIn35mmFilm, DigitalZoomRatio, Orientation, DateTimeOriginal
  --filename-regex named groups lat, lon, agl, yaw, timestamp
  --yaw-from-track estimate missing yaw from the flight direction between frames
  CLI fallbacks    --agl-m, --focal-length-px, --focal-length-mm + --sensor-width-mm,
                   --hfov-deg, --default-pitch-deg, --default-roll-deg

CSV COLUMNS (case-insensitive; aliases accepted; only an image name is required)
  image | filename | image_name | image_path | file
  lat | latitude | gps_lat          lon | lng | longitude | gps_lon
  agl | agl_m | alt_agl | relative_altitude | above_ground_altitude | height_agl
  altitude | alt | alt_m           (used as AGL only with --csv-altitude-is-agl)
  yaw | heading | camera_yaw | gimbal_yaw | gpsimgdirection
  pitch | camera_pitch              (convention set by --csv-pitch-convention)
  gimbal_pitch                      (always horizon-zero: -90 = nadir)
  roll | camera_roll | gimbal_roll
  fx | focal_px | focal_length_px   fy   cx   cy
  focal_length_mm  sensor_width_mm  sensor_height_mm  focal_length_35mm
  width | image_width               height | image_height
  timestamp | datetime | time
"""

import argparse
import csv
import json
import math
import os
import re
import sys
import time
from collections import defaultdict
from datetime import datetime

from PIL import Image
import geopandas as gpd
from pyproj import CRS, Geod, Transformer
from shapely.geometry import Point, Polygon, box
from shapely.ops import unary_union

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
M_PER_FT = 0.3048
GEOD = Geod(ellps="WGS84")
POLY_SIMPLIFY_M = 0.005           # detection outline simplification tolerance
MAX_OFFSET_M = 1000.0            # program bound, as in the ray-method write-up
FULL_FRAME_DIAG_MM = 43.2666     # 35 mm-equivalent diagonal
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".tif", ".tiff")
OUT_CRS = "EPSG:4326"
# square metres per unit area of each rate unit; volume = rate * area_m2 / this
RATE_UNIT_M2 = {"gal/acre": 4046.8564224, "L/ha": 10000.0}
RATE_VOLUME_UNIT = {"gal/acre": "gal", "L/ha": "L"}

# EXIF tag ids
T_ORIENTATION = 0x0112
T_EXIF_IFD = 0x8769
T_GPS_IFD = 0x8825
T_DATETIME_ORIGINAL = 0x9003
T_FOCAL_LENGTH = 0x920A
T_FP_XRES = 0xA20E
T_FP_YRES = 0xA20F
T_FP_UNIT = 0xA210
T_DIGITAL_ZOOM = 0xA404
T_FOCAL_35 = 0xA405
FP_UNIT_MM = {2: 25.4, 3: 10.0, 4: 1.0, 5: 0.001}  # inch, cm, mm, um

CSV_ALIASES = {
    "image": ["image", "filename", "image_name", "image_path", "file", "name"],
    "lat": ["lat", "latitude", "gps_lat", "gpslatitude"],
    "lon": ["lon", "lng", "longitude", "gps_lon", "gpslongitude"],
    "agl": ["agl", "agl_m", "alt_agl", "relative_altitude", "relativealtitude",
            "above_ground_altitude", "abovegroundaltitude", "height_agl"],
    "altitude": ["altitude", "alt", "alt_m"],
    "yaw": ["yaw", "heading", "camera_yaw", "gimbal_yaw", "gpsimgdirection", "yaw_deg"],
    "pitch": ["pitch", "camera_pitch", "pitch_deg"],
    "gimbal_pitch": ["gimbal_pitch", "gimbalpitchdegree"],
    "roll": ["roll", "camera_roll", "gimbal_roll", "roll_deg"],
    "fx": ["fx", "focal_px", "focal_length_px"],
    "fy": ["fy"],
    "cx": ["cx"],
    "cy": ["cy"],
    "focal_mm": ["focal_length_mm", "focal_mm", "focallength"],
    "sensor_w_mm": ["sensor_width_mm"],
    "sensor_h_mm": ["sensor_height_mm"],
    "focal_35": ["focal_length_35mm", "focallengthin35mmfilm"],
    "width": ["width", "image_width", "width_px"],
    "height": ["height", "image_height", "height_px"],
    "timestamp": ["timestamp", "datetime", "time", "datetimeoriginal"],
}


def warn(msg):
    print(f"WARNING: {msg}", file=sys.stderr)


def _f(v):
    """float or None; never turns missing into 0."""
    if v is None:
        return None
    try:
        if isinstance(v, tuple) and len(v) == 2:  # (num, den) rationals
            return float(v[0]) / float(v[1]) if float(v[1]) else None
        x = float(v)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError, ZeroDivisionError):
        return None


# ---------------------------------------------------------------------------
# Image directory indexing (unchanged from v1)
# ---------------------------------------------------------------------------

def build_image_index(imagedir):
    index, duplicates = {}, []
    if not imagedir:
        return index
    for root, _dirs, files in os.walk(imagedir):
        for fname in files:
            if fname.lower().endswith(IMAGE_EXTS):
                if fname in index:
                    duplicates.append(fname)
                    continue
                index[fname] = os.path.join(root, fname)
    if duplicates:
        warn(f"{len(duplicates)} duplicate image filename(s) found across "
             f"subfolders of {imagedir} -- first match used for each:")
        for name in duplicates:
            print(f"  - {name}", file=sys.stderr)
    return index


# ---------------------------------------------------------------------------
# Metadata readers: EXIF, XMP, CSV, filename
# ---------------------------------------------------------------------------

def _dms_to_decimal(dms, ref):
    degrees, minutes, seconds = [_f(v) for v in dms]
    if None in (degrees, minutes, seconds):
        return None
    decimal = degrees + minutes / 60.0 + seconds / 3600.0
    if isinstance(ref, bytes):
        ref = ref.decode(errors="ignore")
    if str(ref).strip().upper() in ("S", "W"):
        decimal = -decimal
    return decimal


def read_exif(path):
    """Width/height plus every EXIF field the geometry can use (None if absent)."""
    out = {}
    with Image.open(path) as img:
        out["width"], out["height"] = img.size
        exif = img.getexif()
    if not exif:
        return out
    out["orientation"] = exif.get(T_ORIENTATION)
    gps = exif.get_ifd(T_GPS_IFD) or {}
    if 2 in gps and 4 in gps:
        out["lat"] = _dms_to_decimal(gps[2], gps.get(1, "N"))
        out["lon"] = _dms_to_decimal(gps[4], gps.get(3, "E"))
    if 17 in gps:
        out["yaw"] = _f(gps[17])
    if 6 in gps:
        out["gps_altitude"] = _f(gps[6])
    ex = exif.get_ifd(T_EXIF_IFD) or {}
    out["focal_mm"] = _f(ex.get(T_FOCAL_LENGTH))
    out["fp_xres"] = _f(ex.get(T_FP_XRES))
    out["fp_yres"] = _f(ex.get(T_FP_YRES))
    out["fp_unit"] = ex.get(T_FP_UNIT)
    out["focal_35"] = _f(ex.get(T_FOCAL_35))
    out["zoom"] = _f(ex.get(T_DIGITAL_ZOOM))
    dto = ex.get(T_DATETIME_ORIGINAL)
    if dto:
        try:
            out["timestamp"] = datetime.strptime(str(dto).strip(), "%Y:%m:%d %H:%M:%S")
        except ValueError:
            pass
    return out


_XMP_ATTR = re.compile(r'([A-Za-z][\w-]*):([A-Za-z][\w]*)\s*=\s*"([^"]*)"')
_XMP_ELEM = re.compile(r"<([A-Za-z][\w-]*):([A-Za-z][\w]*)>([^<]*)</\1:\2>")


def read_xmp(path, max_bytes=2_000_000):
    """Returns {'prefix:Name': value} for every simple XMP property found."""
    with open(path, "rb") as fh:
        data = fh.read(max_bytes)
    start = data.find(b"<x:xmpmeta")
    if start < 0:
        return {}
    end = data.find(b"</x:xmpmeta>", start)
    text = data[start:end if end > 0 else len(data)].decode("utf-8", errors="ignore")
    props = {}
    for rx in (_XMP_ATTR, _XMP_ELEM):
        for prefix, name, value in rx.findall(text):
            props.setdefault(f"{prefix}:{name}", value.strip())
    return props


def interpret_xmp(props):
    """Map vendor XMP to the internal convention (pitch/roll 0 = nadir)."""
    out = {}
    lower = {k.lower(): v for k, v in props.items()}

    def get(*keys):
        for k in keys:
            v = _f(lower.get(k.lower()))
            if v is not None:
                return v
        return None

    # Pix4D 'Camera' namespace (Parrot ANAFI): 0,0,0 = nadir, image top north.
    for k, src in (("yaw", "camera:yaw"), ("pitch", "camera:pitch"), ("roll", "camera:roll")):
        v = get(src)
        if v is not None:
            out[k] = (v, f"xmp:{src}")
    v = get("camera:abovegroundaltitude")
    if v is not None:
        out["agl"] = (v, "xmp:Camera:AboveGroundAltitude")

    # DJI: gimbal pitch is horizon-zero (-90 = nadir) -> +90.
    if "yaw" not in out:
        v = get("drone-dji:gimbalyawdegree")
        if v is not None:
            out["yaw"] = (v, "xmp:drone-dji:GimbalYawDegree")
    if "pitch" not in out:
        v = get("drone-dji:gimbalpitchdegree")
        if v is not None:
            out["pitch"] = (v + 90.0, "xmp:drone-dji:GimbalPitchDegree(+90)")
    if "roll" not in out:
        v = get("drone-dji:gimbalrolldegree")
        if v is not None:
            out["roll"] = (v, "xmp:drone-dji:GimbalRollDegree")
    if "agl" not in out:
        v = get("drone-dji:relativealtitude")
        if v is not None:
            out["agl"] = (v, "xmp:drone-dji:RelativeAltitude")
    v = get("drone-dji:calibratedfocallength")
    if v is not None:
        out["fx"] = out["fy"] = (v, "xmp:drone-dji:CalibratedFocalLength")
        cx, cy = get("drone-dji:calibratedopticalcenterx"), get("drone-dji:calibratedopticalcentery")
        if cx is not None and cy is not None:
            out["cx"], out["cy"] = (cx, "xmp:drone-dji"), (cy, "xmp:drone-dji")
    return out


def load_metadata_csv(path, pitch_convention, altitude_is_agl):
    """{basename: {field: (value, source)}} from a CSV, by column alias."""
    rows = {}
    with open(path, newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        if not reader.fieldnames:
            raise ValueError(f"{path}: empty CSV")
        cols = {c.strip().lower(): c for c in reader.fieldnames}
        colmap = {}
        for key, aliases in CSV_ALIASES.items():
            for a in aliases:
                if a in cols:
                    colmap[key] = cols[a]
                    break
        if "image" not in colmap:
            raise ValueError(f"{path}: needs an image column (one of {CSV_ALIASES['image']})")
        if "altitude" in colmap and "agl" not in colmap and not altitude_is_agl:
            warn(f"{path}: column '{colmap['altitude']}' ignored -- pass "
                 f"--csv-altitude-is-agl if it is height above ground")
        for r in reader:
            name = os.path.basename((r.get(colmap["image"]) or "").strip())
            if not name:
                continue
            m = {}
            for key, col in colmap.items():
                if key == "image":
                    continue
                raw = (r.get(col) or "").strip()
                if raw == "":
                    continue
                src = f"csv:{col}"
                if key == "timestamp":
                    ts = _parse_time(raw)
                    if ts:
                        m["timestamp"] = (ts, src)
                    continue
                v = _f(raw)
                if v is None:
                    continue
                if key == "altitude":
                    if altitude_is_agl and "agl" not in colmap:
                        m["agl"] = (v, src)
                elif key == "gimbal_pitch":
                    m.setdefault("pitch", (v + 90.0, src + "(+90)"))
                elif key == "pitch":
                    m["pitch"] = (v + 90.0, src + "(+90)") if pitch_convention == "horizon-zero" else (v, src)
                else:
                    m[key] = (v, src)
            rows[name] = m
    return rows


def _parse_time(raw):
    for fmt in ("%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S.%f",
                "%Y-%m-%d %H:%M:%S", "%Y:%m:%d %H:%M:%S", "%Y%m%d%H%M%S", "%Y%m%d_%H%M%S"):
        try:
            return datetime.strptime(raw.strip(), fmt)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(raw.strip())
    except ValueError:
        return None


def parse_filename(name, regex, ts_format):
    if not regex:
        return {}
    m = regex.search(name)
    if not m:
        return {}
    out = {}
    for key in ("lat", "lon", "agl", "yaw"):
        if key in m.groupdict() and m.group(key) is not None:
            v = _f(m.group(key))
            if v is not None:
                out[key] = (v, "filename")
    if "timestamp" in m.groupdict() and m.group("timestamp"):
        raw = m.group("timestamp")
        ts = None
        if ts_format:
            try:
                ts = datetime.strptime(raw, ts_format)
            except ValueError:
                ts = None
        ts = ts or _parse_time(raw)
        if ts:
            out["timestamp"] = (ts, "filename")
    return out


# ---------------------------------------------------------------------------
# Per-image metadata resolution
# ---------------------------------------------------------------------------

class ImageMeta:
    FIELDS = ("lat", "lon", "agl", "yaw", "pitch", "roll", "fx", "fy", "cx", "cy",
              "width", "height", "timestamp")

    def __init__(self, name):
        self.name = name
        self.values = {}
        self.sources = {}
        self.notes = []
        self.method = None

    def get(self, k):
        return self.values.get(k)

    def set(self, k, v, src):
        if v is None or k in self.values:
            return
        self.values[k] = v
        self.sources[k] = src


def resolve_intrinsics(meta, exif, cand, args):
    """Fill fx, fy (pixels). Order: explicit px > mm+sensor > XMP calibrated >
    EXIF focal-plane > CLI > 35 mm equivalent > --hfov-deg > legacy footprint+AGL."""
    W, H = meta.get("width"), meta.get("height")
    if not W or not H:
        return

    def put(fx, fy, src):
        if fx and fy and fx > 0 and fy > 0 and meta.get("fx") is None:
            meta.set("fx", fx, src)
            meta.set("fy", fy, src)

    for c in cand:  # CSV then XMP, in priority order
        if "fx" in c:
            fx = c["fx"][0]
            fy = c.get("fy", c["fx"])[0]
            put(fx, fy, c["fx"][1])
            if "cx" in c and "cy" in c:
                meta.set("cx", c["cx"][0], c["cx"][1])
                meta.set("cy", c["cy"][0], c["cy"][1])
        if "focal_mm" in c and "sensor_w_mm" in c:
            f, sw = c["focal_mm"][0], c["sensor_w_mm"][0]
            sh = c.get("sensor_h_mm", (sw * H / W, None))[0]
            put(f * W / sw, f * H / sh, f"{c['focal_mm'][1]}+sensor_mm")
    zoom = exif.get("zoom") or 1.0
    if exif.get("focal_mm") and exif.get("fp_xres") and exif.get("fp_unit") in FP_UNIT_MM:
        unit = FP_UNIT_MM[exif["fp_unit"]]
        fx = exif["focal_mm"] * exif["fp_xres"] / unit
        fy = exif["focal_mm"] * (exif.get("fp_yres") or exif["fp_xres"]) / unit
        put(fx, fy, "exif:FocalLength+FocalPlaneResolution")
    if args.focal_length_px:
        put(args.focal_length_px, args.focal_length_px, "cli:--focal-length-px")
    if args.focal_length_mm and args.sensor_width_mm:
        sh = args.sensor_height_mm or args.sensor_width_mm * H / W
        put(args.focal_length_mm * W / args.sensor_width_mm,
            args.focal_length_mm * H / sh, "cli:--focal-length-mm+--sensor-width-mm")
    f35 = None
    for c in cand:
        if "focal_35" in c:
            f35 = c["focal_35"]
            break
    if f35 is None and exif.get("focal_35"):
        f35 = (exif["focal_35"], "exif:FocalLengthIn35mmFilm")
    if f35:
        f = f35[0] * math.hypot(W, H) / FULL_FRAME_DIAG_MM
        put(f, f, f35[1] + "(35mm-equivalent, approximate)")
    if args.hfov_deg:
        f = (W / 2.0) / math.tan(math.radians(args.hfov_deg) / 2.0)
        put(f, f, "cli:--hfov-deg")
    agl = meta.get("agl")
    if args.fov_explicit and agl:
        put(W * agl / (args.fov_width_ft * M_PER_FT),
            H * agl / (args.fov_height_ft * M_PER_FT), "cli:--fov-*-ft+AGL")
    if zoom and zoom > 1.0 and meta.get("fx") is not None and \
            meta.sources.get("fx", "").startswith("exif:"):
        meta.values["fx"] *= zoom
        meta.values["fy"] *= zoom
        meta.notes.append(f"digital zoom {zoom}x applied to focal length")


def resolve_image(name, path, csv_row, fn_fields, args):
    meta = ImageMeta(name)
    exif, xmp = {}, {}
    if path:
        try:
            exif = read_exif(path)
        except Exception as e:  # unreadable image
            meta.notes.append(f"image unreadable: {e}")
        if "xmp" in args.metadata_priority:  # skip reading up to 2 MB per image when unused
            try:
                xmp = interpret_xmp(read_xmp(path))
            except OSError:
                xmp = {}
    exif_c = {k: (exif[k], f"exif:{k}") for k in ("lat", "lon", "yaw", "timestamp")
              if exif.get(k) is not None}
    if "yaw" in exif_c:
        exif_c["yaw"] = (exif["yaw"], "exif:GPSImgDirection")

    order = {"csv": csv_row or {}, "xmp": xmp, "exif": exif_c, "filename": fn_fields or {}}
    cands = [order[s] for s in args.metadata_priority]

    meta.set("width", (csv_row or {}).get("width", (None,))[0], "csv")
    meta.set("height", (csv_row or {}).get("height", (None,))[0], "csv")
    meta.set("width", exif.get("width"), "image")
    meta.set("height", exif.get("height"), "image")

    for k in ("lat", "lon", "agl", "yaw", "pitch", "roll", "timestamp"):
        for c in cands:
            if k in c:
                meta.set(k, c[k][0], c[k][1])
                break
    if meta.get("agl") is None and args.agl_m:
        meta.set("agl", args.agl_m, "cli:--agl-m")

    resolve_intrinsics(meta, exif, [order[s] for s in args.metadata_priority if s in ("csv", "xmp")], args)

    W, H = meta.get("width"), meta.get("height")
    if W and H:
        meta.set("cx", W / 2.0, "assumed:image centre")
        meta.set("cy", H / 2.0, "assumed:image centre")

    if exif.get("orientation") not in (None, 1):
        meta.notes.append(f"EXIF Orientation={exif['orientation']} (pixel axes may be rotated)")
    if meta.get("agl") is not None and meta.get("agl") <= 0:
        meta.notes.append(f"non-positive AGL {meta.get('agl')} ignored")
        meta.values.pop("agl")
        meta.sources.pop("agl")
    return meta


def fill_yaw_from_track(metas, min_move_m=0.5):
    """Missing yaw <- course over ground between neighbouring frames."""
    seq = [m for m in metas if m.get("lat") is not None and m.get("lon") is not None]
    if len(seq) < 2:
        return
    if all(m.get("timestamp") for m in seq):
        seq.sort(key=lambda m: m.get("timestamp"))
    else:
        seq.sort(key=lambda m: m.name)
    for i, m in enumerate(seq):
        if m.get("yaw") is not None:
            continue
        az = None
        for j in (i + 1, i - 1):
            if 0 <= j < len(seq):
                a, b = (m, seq[j]) if j > i else (seq[j], m)
                fwd, _back, dist = GEOD.inv(a.get("lon"), a.get("lat"), b.get("lon"), b.get("lat"))
                if dist >= min_move_m:
                    az = fwd % 360.0
                    break
        if az is not None:
            m.set("yaw", az, "track:course between frames (estimate)")


def finalize_assumptions(meta, args):
    if meta.get("yaw") is None:
        meta.set("yaw", 0.0, "assumed:0 (no yaw metadata)")
    meta.values["yaw"] = (meta.values["yaw"] + args.yaw_offset_deg) % 360.0
    if args.yaw_offset_deg:
        meta.sources["yaw"] += f"+offset{args.yaw_offset_deg:g}"
    if meta.get("pitch") is None:
        meta.set("pitch", args.default_pitch_deg,
                 "cli:--default-pitch-deg" if args.default_pitch_deg else "assumed:nadir")
    if meta.get("roll") is None:
        meta.set("roll", args.default_roll_deg,
                 "cli:--default-roll-deg" if args.default_roll_deg else "assumed:nadir")
    if abs(meta.get("pitch")) > 45:
        meta.notes.append(f"pitch {meta.get('pitch'):.1f} deg from nadir -- check the pitch convention")

    can_ray = all(meta.get(k) is not None for k in ("lat", "lon", "agl", "fx", "fy", "width", "height"))
    can_fp = all(meta.get(k) is not None for k in ("lat", "lon", "width", "height"))
    if args.geolocation == "ray":
        meta.method = "ray" if can_ray else None
    elif args.geolocation == "footprint":
        meta.method = "footprint" if can_fp else None
    else:
        meta.method = "ray" if can_ray else ("footprint" if can_fp else None)
    if meta.method is None:
        missing = [k for k in ("lat", "lon", "agl", "fx", "width")
                   if meta.get(k) is None]
        meta.notes.append(f"cannot geolocate ({args.geolocation}); missing: {', '.join(missing)}")
    elif meta.method == "footprint" and args.geolocation == "auto":
        missing = [k for k in ("agl", "fx") if meta.get(k) is None]
        meta.notes.append(f"footprint model used; missing for ray: {', '.join(missing)}")
    if args.require_yaw and meta.sources.get("yaw", "").startswith("assumed"):
        meta.notes.append("skipped: --require-yaw and no yaw metadata")
        meta.method = None


# ---------------------------------------------------------------------------
# Geometry
# ---------------------------------------------------------------------------

def _rot(yaw, pitch, roll):
    """R = Rz(yaw) Ry(pitch) Rx(roll), degrees -> 3x3 nested lists."""
    y, p, r = (math.radians(a) for a in (yaw, pitch, roll))
    cz, sz, cy_, sy, cx_, sx = math.cos(y), math.sin(y), math.cos(p), math.sin(p), math.cos(r), math.sin(r)
    Rz = [[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]]
    Ry = [[cy_, 0, sy], [0, 1, 0], [-sy, 0, cy_]]
    Rx = [[1, 0, 0], [0, cx_, -sx], [0, sx, cx_]]

    def mm(A, B):
        return [[sum(A[i][k] * B[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
    return mm(mm(Rz, Ry), Rx)


def pixel_ray_enu(meta, u, v):
    """Pixel -> (dE, dN, dU) direction. Camera axes right/down/forward; the
    attitude frame at yaw=pitch=roll=0 looks straight down, image top north."""
    dc = ((u - meta.get("cx")) / meta.get("fx"), (v - meta.get("cy")) / meta.get("fy"), 1.0)
    da = (-dc[1], dc[0], dc[2])                     # B: (top, right, forward)
    R = meta._R
    ned = [sum(R[i][k] * da[k] for k in range(3)) for i in range(3)]
    return ned[1], ned[0], -ned[2]                   # A: NED -> ENU


class DemSurface:
    def __init__(self, path):
        try:
            import rasterio
        except ImportError as e:
            raise SystemExit("--dem needs the 'rasterio' package") from e
        with rasterio.open(path) as ds:
            if ds.count < 1:
                raise SystemExit(f"{path}: no raster band")
            if ds.width * ds.height > 25_000_000:
                warn(f"{path}: large DEM ({ds.width}x{ds.height}); consider cropping it")
            self.z = ds.read(1, masked=True).astype("float64").filled(float("nan"))
            self.inv = ~ds.transform
            self.res = min(abs(ds.transform.a), abs(ds.transform.e))
            crs = ds.crs
        if crs is None or not CRS.from_user_input(crs).is_projected:
            raise SystemExit(f"{path}: DEM must have a projected CRS (metres)")
        self.tf = Transformer.from_crs("EPSG:4326", crs, always_xy=True)

    def sample(self, lon, lat):
        x, y = self.tf.transform(lon, lat)
        col, row = self.inv * (x, y)
        c0, r0 = math.floor(col - 0.5), math.floor(row - 0.5)
        a, b = col - 0.5 - c0, row - 0.5 - r0
        h, w = self.z.shape
        if not (0 <= c0 < w - 1 and 0 <= r0 < h - 1):
            return None
        z00, z10 = self.z[r0, c0], self.z[r0, c0 + 1]
        z01, z11 = self.z[r0 + 1, c0], self.z[r0 + 1, c0 + 1]
        val = (1 - b) * ((1 - a) * z00 + a * z10) + b * ((1 - a) * z01 + a * z11)
        return None if math.isnan(val) else float(val)


def _offset_to_lonlat(lon0, lat0, east_m, north_m):
    dist = math.hypot(east_m, north_m)
    if dist == 0:
        return lon0, lat0
    az = math.degrees(math.atan2(east_m, north_m))
    lon, lat, _ = GEOD.fwd(lon0, lat0, az, dist)
    return lon, lat


def intersect_ground(meta, d, dem=None, step_m=0.25):
    """Returns (east_m, north_m, note) or None. Flat ground unless a DEM is given."""
    h = meta.get("agl")
    dE, dN, dU = d
    if dU >= 0:
        return None
    t_flat = -h / dU
    if dem is None:
        return t_flat * dE, t_flat * dN, None
    lon0, lat0 = meta.get("lon"), meta.get("lat")
    H0 = dem.sample(lon0, lat0)
    if H0 is None:
        return t_flat * dE, t_flat * dN, "DEM has no value below camera; flat ground used"
    norm = math.sqrt(dE * dE + dN * dN + dU * dU)
    dt = min(step_m, dem.res / 4.0) / norm

    def F(t):
        lon, lat = _offset_to_lonlat(lon0, lat0, t * dE, t * dN)
        Ht = dem.sample(lon, lat)
        return None if Ht is None else h + t * dU - (Ht - H0)

    t_prev, f_prev, t = 0.0, h, dt
    while t * math.hypot(dE, dN) <= MAX_OFFSET_M:
        f = F(t)
        if f is None:
            return t_flat * dE, t_flat * dN, "ray left the DEM; flat ground used"
        if f <= 0:
            lo, hi = t_prev, t
            for _ in range(60):
                if (hi - lo) * norm <= 0.001:
                    break
                mid = (lo + hi) / 2
                fm = F(mid)
                if fm is None:
                    break
                lo, hi = (mid, hi) if fm > 0 else (lo, mid)
            tm = (lo + hi) / 2
            return tm * dE, tm * dN, None
        t_prev, f_prev, t = t, f, t + dt
    return None


def gps_offset_m(meta, args):
    """v1 GPS/optical offset: given in the image frame (x right, y top), feet."""
    dx, dy = args.gps_offset_x_ft * M_PER_FT, args.gps_offset_y_ft * M_PER_FT
    if not dx and not dy:
        return 0.0, 0.0
    th = math.radians(meta.get("yaw"))
    return dx * math.cos(th) + dy * math.sin(th), -dx * math.sin(th) + dy * math.cos(th)


def project_pixel(meta, u, v, args, dem=None):
    """Pixel -> (lon, lat) or None, with the image's chosen method."""
    W, H = meta.get("width"), meta.get("height")
    if meta.method == "ray":
        hit = intersect_ground(meta, pixel_ray_enu(meta, u, v), dem)
        if hit is None:
            return None
        east, north, note = hit
        if note and note not in meta.notes:
            meta.notes.append(note)
    else:  # v1 footprint model
        local_dx = (u / W - 0.5) * args.fov_width_ft * M_PER_FT
        local_dy = (0.5 - v / H) * args.fov_height_ft * M_PER_FT
        th = math.radians(meta.get("yaw"))
        east = local_dx * math.cos(th) + local_dy * math.sin(th)
        north = -local_dx * math.sin(th) + local_dy * math.cos(th)
    ox, oy = gps_offset_m(meta, args)
    east, north = east + ox, north + oy
    if math.hypot(east, north) > MAX_OFFSET_M:
        return None
    return _offset_to_lonlat(meta.get("lon"), meta.get("lat"), east, north)


def image_footprint(meta, args, dem=None, n_edge=4):
    """Ground outline of the whole image (edges sampled), or None."""
    W, H = meta.get("width"), meta.get("height")
    pts = []
    for i in range(n_edge):
        pts.append((W * i / n_edge, 0))
    for i in range(n_edge):
        pts.append((W, H * i / n_edge))
    for i in range(n_edge):
        pts.append((W - W * i / n_edge, H))
    for i in range(n_edge):
        pts.append((0, H - H * i / n_edge))
    ring = []
    for u, v in pts:
        p = project_pixel(meta, u, v, args, dem)
        if p is None:
            return None
        ring.append(p)
    poly = Polygon(ring)
    return poly if poly.is_valid and poly.area > 0 else poly.buffer(0)


# ---------------------------------------------------------------------------
# Detections JSON parsing (unchanged from v1)
# ---------------------------------------------------------------------------

def load_and_group_annotations(json_path, class_filter, score_threshold):
    with open(json_path, "r") as f:
        data = json.load(f)
    annotations = data.get("annotations", [])
    if isinstance(annotations, dict):
        # Workflow Studio segmentation format: {"<image>": [{"label","score","points":[{"x","y"}]}]}
        annotations = [dict(o, image_path=name) for name, objs in annotations.items() for o in (objs or [])]
    grouped = defaultdict(list)
    dropped_class = dropped_score = dropped_no_score = 0
    seen_classes = defaultdict(int)
    keep_all = class_filter is None or class_filter.strip().lower() in ("", "all")
    wanted = None if keep_all else class_filter.strip().lower()
    for ann in annotations:
        raw_class = ann.get("class", ann.get("label"))
        seen_classes[str(raw_class)] += 1
        if not keep_all and str(raw_class).strip().lower() != wanted:
            dropped_class += 1
            continue
        score = ann.get("score")
        if score is None:
            dropped_no_score += 1
            score = 1.0
        if score < score_threshold:
            dropped_score += 1
            continue
        pts = polygon_px(ann)
        if pts is not None:
            ann["_poly_px"] = pts
            if not ann.get("bounding_box"):
                xs, ys = [p[0] for p in pts], [p[1] for p in pts]
                ann["bounding_box"] = [min(xs), min(ys), max(xs), max(ys)]
        if not ann.get("bounding_box"):
            warn(f"annotation without bounding_box or polygon skipped ({ann.get('image_path')})")
            continue
        grouped[os.path.basename(ann["image_path"])].append(ann)
    kept = sum(len(v) for v in grouped.values())
    print(f"Loaded {len(annotations)} annotations -> kept {kept} after filtering "
          f"(class-filtered: {dropped_class}, score-filtered: {dropped_score}, "
          f"missing-score-but-kept: {dropped_no_score})")
    if annotations and not kept:
        summary = ", ".join(f"{n!r} x{c}" for n, c in
                            sorted(seen_classes.items(), key=lambda kv: -kv[1])[:10])
        warn(f"every annotation was filtered out. --class-filter={class_filter!r}, "
             f"--score-threshold={score_threshold}; classes present in {json_path}: "
             f"{summary}. Use --class-filter all to keep every class.")
    return grouped


def polygon_px(ann):
    """Polygon in pixels from 'points' [{x,y}] / [[x,y]] / flat list, or 'segmentation'; else None."""
    g = ann.get("points") or ann.get("polygon") or ann.get("segmentation")
    if not g:
        return None
    if isinstance(g, list) and g and isinstance(g[0], dict):
        pts = [(float(q["x"]), float(q["y"])) for q in g if "x" in q and "y" in q]
    elif isinstance(g, list) and g and isinstance(g[0], (list, tuple)):
        if g and isinstance(g[0][0], (list, tuple)):
            g = max(g, key=len)  # several rings: keep the largest
        if len(g[0]) > 2 and all(isinstance(t, (int, float)) for t in g[0]):
            g = list(zip(g[0][0::2], g[0][1::2]))  # COCO [[x1,y1,x2,y2,...]]
        pts = [(float(q[0]), float(q[1])) for q in g]
    elif isinstance(g, list) and g and isinstance(g[0], (int, float)):
        pts = [(float(x), float(y)) for x, y in zip(g[0::2], g[1::2])]
    else:
        return None
    return pts if len(pts) >= 3 else None


def polygon_anchor_px(pts, width_px, height_px):
    """A point guaranteed inside the (clamped) image polygon."""
    clamped = [(max(0.0, min(x, width_px)), max(0.0, min(y, height_px))) for x, y in pts]
    poly = Polygon(clamped).buffer(0)
    if poly.is_empty:
        return None
    p = poly.representative_point()
    return p.x, p.y


def bbox_center_px(bbox, width_px, height_px):
    x1, y1, x2, y2 = bbox
    x1, x2 = max(0, min(x1, width_px)), max(0, min(x2, width_px))
    y1, y2 = max(0, min(y1, height_px)), max(0, min(y2, height_px))
    return (x1 + x2) / 2.0, (y1 + y2) / 2.0


# ---------------------------------------------------------------------------
# Spray logic (unchanged from v1)
# ---------------------------------------------------------------------------

def spray_decision_binary(count):
    return "Yes" if count > 0 else "No"


def spray_decision_custom(count, levels, thresholds):
    if count <= 0:
        return "No"
    decision = "No"
    for level, threshold in zip(levels, thresholds):
        if count >= threshold:
            decision = level
    return decision


def rate_table(args):
    """spray_decision -> (rate_fraction, rate or None), or None when no rate was asked for.

    custom + --spray-rates: one entry per level. fraction mode multiplies by
    --label-rate (rate is None without it); absolute mode takes the rates as given.
    binary + --label-rate: sprayed cells ("Yes") get the label rate."""
    table = {"No": (0.0, 0.0)}
    if args.spray_rates:
        for level, value in zip(args.spray_levels, args.spray_rates):
            if args.rate_mode == "absolute":
                frac = value / args.label_rate if args.label_rate else None
                table[level] = (frac, value)
            else:
                table[level] = (value, value * args.label_rate if args.label_rate is not None else None)
        return table
    if args.spray_mode == "binary" and args.label_rate is not None:
        table["Yes"] = (1.0, args.label_rate)
        return table
    return None


def legend_rows(args, gcells, rates):
    """One row per spray decision, lowest first, ending with the highest level:
    what it means (metric, threshold) and how much was applied. Written to the
    GeoPackage as the non-spatial 'spray_legend' table so a viewer can label the
    map from the file itself rather than from settings it may not have."""
    area = args.spray_metric == "area"
    unit = "% cover" if area else "detections"
    if args.spray_mode == "custom":
        names = list(args.spray_levels)
        mins = list(args.spray_thresholds)
    else:
        names = ["Yes"]
        mins = [args.min_weed_percent if area else 1]
    rows = [{"level_index": 0, "spray_decision": "No", "threshold_min": None,
             "threshold_max": mins[0] if mins else None}]
    for i, (name, lo) in enumerate(zip(names, mins)):
        rows.append({"level_index": i + 1, "spray_decision": name, "threshold_min": lo,
                     "threshold_max": mins[i + 1] if i + 1 < len(mins) else None})
    have_vol = len(gcells) and "volume" in gcells.columns
    for row in rows:
        row["metric"] = args.spray_metric
        row["metric_unit"] = unit
        sel = gcells[gcells["spray_decision"] == row["spray_decision"]] if len(gcells) else gcells
        row["cell_count"] = int(len(sel))
        row["area_m2"] = round(float(sel.geometry.area.sum()), 2) if len(sel) else 0.0
        frac, rate = (rates or {}).get(row["spray_decision"], (None, None))
        row["rate_fraction"] = frac
        row["rate"] = rate
        row["rate_unit"] = args.rate_unit if rates else None
        row["volume"] = round(float(sel["volume"].sum()), 4) if have_vol and len(sel) else (0.0 if have_vol else None)
    return rows


# ---------------------------------------------------------------------------
# Layers
# ---------------------------------------------------------------------------

def empty_gdf(columns):
    return gpd.GeoDataFrame(columns=columns, geometry="geometry", crs=OUT_CRS)


def local_crs(geoms_4326):
    return gpd.GeoSeries(geoms_4326, crs=OUT_CRS).estimate_utm_crs()


def build_boundary(args, points, footprints, utm):
    """(polygon in UTM or None, source label). Order per --boundary-mode."""
    mode = args.boundary_mode
    if args.boundary_file and mode in ("auto", "file"):
        b = gpd.read_file(args.boundary_file)
        if b.crs is None:
            warn(f"{args.boundary_file} has no CRS; assuming EPSG:4326")
            b = b.set_crs(OUT_CRS)
        return b.to_crs(utm).union_all(), "file"
    if mode == "file":
        raise SystemExit("--boundary-mode file needs --boundary-file")
    if mode in ("auto", "footprints") and footprints:
        geom = gpd.GeoSeries([f["geometry"] for f in footprints], crs=OUT_CRS).to_crs(utm).union_all()
        if args.boundary_hull:
            geom = geom.convex_hull
        return geom, "image_footprints"
    if mode == "footprints":
        warn("no image footprints could be computed; falling back to detections hull")
    if points:
        hull = gpd.GeoSeries([p["geometry"] for p in points], crs=OUT_CRS).to_crs(utm).union_all().convex_hull
        if hull.area <= 0:  # 1-2 points: give it a usable area
            hull = hull.buffer(max(args.grid_width, args.grid_height) * M_PER_FT / 2.0)
        return hull, "detections_convex_hull"
    return None, None


def merge_patches_vote(det, fps, threshold):
    """Merge per-image detection polygons (UTM) by majority vote: a piece of ground is weed
    when at least `threshold` of the images that cover it detected weed there. Avoids the
    growth of a plain union of slightly misregistered views, and drops one-off detections.
    det, fps: lists of (geometry, image_name).

    Segmentation masks arrive as pixel staircases (hundreds of vertices each); overlapping
    frames make GEOS noding of all of them at once fall back to snap-rounding and stall. So
    outlines are simplified to 5 mm and snapped to 1 mm, and each cluster of overlapping
    detections (a part of their union) is noded and voted on separately."""
    import shapely
    from shapely import STRtree

    def clean(g, tol):
        if tol:
            g = shapely.simplify(g, tol, preserve_topology=True)
        g = shapely.make_valid(shapely.set_precision(g, 0.001)).buffer(0)
        return g if not g.is_empty else None
    det = [(c, n) for c, n in ((clean(g, POLY_SIMPLIFY_M), n) for g, n in det) if c is not None]
    fps = [(c, n) for c, n in ((clean(g, 0), n) for g, n in fps) if c is not None]
    if not det:
        return Polygon()
    det_union = unary_union([g for g, _ in det])
    if det_union.is_empty:
        return det_union
    det_tree = STRtree([g for g, _ in det])
    fp_tree = STRtree([g for g, _ in fps]) if fps else None
    keep = []
    for cluster in shapely.get_parts(det_union):
        zone = cluster.buffer(0.01)
        lines = [det[i][0].boundary for i in det_tree.query(zone, predicate="intersects")]
        covering = fp_tree.query(zone, predicate="intersects") if fp_tree is not None else []
        for g in (fps[i][0] for i in covering):
            b = g.boundary.intersection(zone)
            if not b.is_empty:
                lines.append(b)
        faces = shapely.get_parts(shapely.polygonize(shapely.get_parts(unary_union(lines))))
        shapely.prepare(cluster)
        for f in faces:
            if f.area <= 1e-6:
                continue
            rp = f.representative_point()
            if not cluster.contains(rp):
                continue
            pos = {det[i][1] for i in det_tree.query(rp, predicate="within")}
            cov = {fps[i][1] for i in fp_tree.query(rp, predicate="within")} if fp_tree is not None else set()
            cov |= pos
            if cov and len(pos) / len(cov) >= threshold:
                keep.append(f)
    return unary_union(keep).buffer(0) if keep else Polygon()


def stage(msg, t0):
    """Progress line with the seconds since t0; returns a fresh t0."""
    print(f"{msg} ({time.time() - t0:.0f}s)", flush=True)
    return time.time()


def build_grid(points_utm, boundary_utm, clip, cell_w_m, cell_h_m):
    """Cells in UTM covering the boundary (or, v1-style, the detections).

    Cell edges sit on integer multiples of the cell size, so two runs over the
    same area share cells (grid_col, grid_row) even when their extents differ."""
    if boundary_utm is not None and clip:
        minx, miny, maxx, maxy = boundary_utm.bounds
    elif points_utm:
        xs = [p.x for p in points_utm]
        ys = [p.y for p in points_utm]
        minx, miny, maxx, maxy = min(xs), min(ys), max(xs), max(ys)
    else:
        return []
    c0, c1 = math.floor(minx / cell_w_m), math.floor(maxx / cell_w_m)
    r0, r1 = math.floor(miny / cell_h_m), math.floor(maxy / cell_h_m)
    cells, cid = [], 0
    for r in range(r0, r1 + 1):
        for c in range(c0, c1 + 1):
            cell = box(c * cell_w_m, r * cell_h_m, (c + 1) * cell_w_m, (r + 1) * cell_h_m)
            if boundary_utm is not None and clip:
                if not cell.intersects(boundary_utm):
                    continue
                cell = cell.intersection(boundary_utm)
                if cell.is_empty or cell.area <= 0:
                    continue
            cells.append({"cell_id": cid, "grid_col": c, "grid_row": r, "geometry": cell})
            cid += 1
    return cells


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def parse_args(argv=None):
    p = argparse.ArgumentParser(description="Generate GeoPackage from drone detections (v2)")
    g = p.add_argument_group("v1 arguments (unchanged)")
    g.add_argument("--json", required=True, help="Input JSON path (detections)")
    g.add_argument("--outdir", required=True, help="Output directory")
    g.add_argument("--imagedir", help="Source images, searched recursively. Optional when "
                                      "--metadata-csv gives width/height for every image")
    g.add_argument("--grid-width", type=float, default=30, help="Cell width in feet")
    g.add_argument("--grid-height", type=float, default=30, help="Cell height in feet")
    g.add_argument("--fov-width-ft", type=float, default=None,
                   help="Ground footprint width (ft) for the footprint model; default 29")
    g.add_argument("--fov-height-ft", type=float, default=None,
                   help="Ground footprint height (ft) for the footprint model; default 22")
    g.add_argument("--gps-offset-x-ft", type=float, default=0.0)
    g.add_argument("--gps-offset-y-ft", type=float, default=0.0)
    g.add_argument("--spray-mode", choices=["binary", "custom"], default="binary")
    g.add_argument("--spray-levels", nargs="*", default=[])
    g.add_argument("--spray-thresholds", nargs="*", type=float, default=[],
                   help="count mode: minimum detections per band; area mode: minimum weed %% per band")
    g.add_argument("--score-threshold", type=float, default=0.3)
    g.add_argument("--class-filter", type=str, default="weed")

    n = p.add_argument_group("metadata (all optional)")
    n.add_argument("--metadata-csv", help="Per-image metadata CSV (see module docstring)")
    n.add_argument("--metadata-priority", default=None,
                   help="Source order per field. Default csv,xmp,exif,filename; with "
                        "--geolocation footprint, csv,exif,filename (v1 took yaw from EXIF only)")
    n.add_argument("--csv-pitch-convention", choices=["nadir-zero", "horizon-zero"],
                   default="nadir-zero", help="Meaning of a CSV 'pitch' column")
    n.add_argument("--csv-altitude-is-agl", action="store_true",
                   help="Treat a CSV 'altitude' column as height above ground")
    n.add_argument("--filename-regex", help="Regex with named groups lat, lon, agl, yaw, timestamp")
    n.add_argument("--filename-timestamp-format", help="strptime format for the timestamp group")
    n.add_argument("--yaw-from-track", action="store_true",
                   help="Estimate missing yaw from the flight direction between frames")
    n.add_argument("--yaw-offset-deg", type=float, default=0.0,
                   help="Added to every yaw (camera mounted rotated relative to heading)")
    n.add_argument("--require-yaw", action="store_true",
                   help="Skip images without yaw instead of assuming 0")
    n.add_argument("--agl-m", type=float, help="Fallback height above ground (m)")
    n.add_argument("--focal-length-px", type=float, help="Fallback focal length (px)")
    n.add_argument("--focal-length-mm", type=float, help="Fallback focal length (mm), with --sensor-width-mm")
    n.add_argument("--sensor-width-mm", type=float)
    n.add_argument("--sensor-height-mm", type=float)
    n.add_argument("--hfov-deg", type=float, help="Fallback horizontal field of view (deg)")
    n.add_argument("--default-pitch-deg", type=float, default=0.0, help="Pitch from nadir if unknown")
    n.add_argument("--default-roll-deg", type=float, default=0.0, help="Roll if unknown")

    q = p.add_argument_group("geometry and outputs")
    q.add_argument("--geolocation", choices=["auto", "ray", "footprint"], default="footprint",
                   help="footprint (default, v1 model); auto: ray when the metadata allows it")
    q.add_argument("--dem", help="Optional DEM GeoTIFF (projected CRS, metres) for terrain")
    q.add_argument("--boundary-file", help="Field boundary (any OGR format: GPKG, GeoJSON, SHP)")
    q.add_argument("--boundary-mode", choices=["auto", "file", "footprints", "detections"],
                   default=None,
                   help="Default: file when --boundary-file is given, else detections (v1: convex "
                        "hull of the detections, grid over the detections, unclipped). "
                        "auto: file > image footprints > detections hull")
    q.add_argument("--boundary-hull", action="store_true",
                   help="Use the convex hull of the image footprints as the boundary")
    q.add_argument("--no-clip-grid", action="store_true",
                   help="v1 behaviour: grid over the detections only, not clipped to the boundary")
    q.add_argument("--spray-metric", choices=["count", "area"], default="count",
                   help="count (v1): detections per cell. area: share of the cell covered by the "
                        "merged detection polygons (needs polygons; avoids double-counting overlapping frames)")
    q.add_argument("--patch-merge", choices=["vote", "union"], default="vote",
                   help="How overlapping frames' polygons become weed_patches: vote (default) keeps ground "
                        "that most covering images call weed; union keeps anything any image called weed")
    q.add_argument("--weed-patches", choices=["on", "off"], default="on",
                   help="Build the merged weed_patches layer (and weed_area_m2/weed_fraction per cell) "
                        "whenever the detections are polygons (default on). off skips the merge to save "
                        "time on very large runs; --spray-metric area needs it")
    q.add_argument("--vote-threshold", type=float, default=0.5,
                   help="vote mode: share of covering images that must agree (default 0.5)")
    q.add_argument("--min-weed-percent", type=float, default=1.0,
                   help="area + binary mode: spray a cell when at least this %% is weed (default 1)")
    q.add_argument("--footprint-scope", choices=["all", "annotated"], default="all",
                   help="Footprints for every image found, or only images with detections")

    r = p.add_argument_group("application rates (all optional; without them no rate columns are written)")
    r.add_argument("--spray-rates", nargs="*", type=float, default=[],
                   help="custom mode: one rate per --spray-levels entry (see --rate-mode)")
    r.add_argument("--rate-mode", choices=["fraction", "absolute"], default="fraction",
                   help="fraction: rates are shares of --label-rate (e.g. 0.2 0.6 1); "
                        "absolute: rates are in --rate-unit (e.g. 1 3 5)")
    r.add_argument("--label-rate", type=float, default=None,
                   help="Full / blanket rate in --rate-unit. Optional with --rate-mode absolute "
                        "(defaults to the highest rate). In binary mode it is the rate for sprayed cells")
    r.add_argument("--rate-unit", choices=list(RATE_UNIT_M2), default="gal/acre",
                   help="Unit of the rates; cell volumes are in gallons (gal/acre) or litres (L/ha)")

    args = p.parse_args(argv)
    if args.spray_mode == "custom":
        if len(args.spray_levels) != len(args.spray_thresholds):
            p.error("--spray-levels and --spray-thresholds must have the same count")
        if not args.spray_levels:
            p.error("--spray-mode custom requires --spray-levels and --spray-thresholds")
        increasing = all(b > a for a, b in zip(args.spray_thresholds, args.spray_thresholds[1:]))
        if not increasing:
            if args.spray_rates:
                p.error("--spray-thresholds must be increasing when --spray-rates is given")
            # Accepted before rates existed; kept running so old templates still work.
            warn("--spray-thresholds are not increasing; a cell gets the last level it reaches "
                 "in the order given.")
    if args.spray_rates:
        if args.spray_mode != "custom":
            p.error("--spray-rates needs --spray-mode custom")
        if len(args.spray_rates) != len(args.spray_levels):
            p.error("--spray-rates needs one rate per --spray-levels entry")
        if any(x < 0 for x in args.spray_rates):
            p.error("--spray-rates must not be negative")
    if args.rate_mode == "absolute" and not args.spray_rates:
        p.error("--rate-mode absolute needs --spray-rates")
    if args.label_rate is not None and args.label_rate <= 0:
        p.error("--label-rate must be positive")
    if args.rate_mode == "absolute" and args.label_rate is None:
        args.label_rate = max(args.spray_rates) or None
    if not args.imagedir and not args.metadata_csv:
        p.error("give --imagedir, --metadata-csv, or both")
    if args.boundary_mode is None:
        args.boundary_mode = "file" if args.boundary_file else "detections"
    args.fov_explicit = args.fov_width_ft is not None and args.fov_height_ft is not None
    args.fov_width_ft = 29.0 if args.fov_width_ft is None else args.fov_width_ft
    args.fov_height_ft = 22.0 if args.fov_height_ft is None else args.fov_height_ft
    if args.metadata_priority is None:
        # The footprint model reads nothing from XMP but yaw, and v1 took yaw from
        # EXIF GPSImgDirection (else 0): leaving XMP out keeps a v1 command line on
        # DJI/Parrot imagery, whose XMP gimbal yaw can differ, on its v1 positions.
        args.metadata_priority = ("csv,exif,filename" if args.geolocation == "footprint"
                                  else "csv,xmp,exif,filename")
    args.metadata_priority = [s.strip() for s in args.metadata_priority.split(",") if s.strip()]
    bad = set(args.metadata_priority) - {"csv", "xmp", "exif", "filename"}
    if bad:
        p.error(f"unknown --metadata-priority source(s): {', '.join(sorted(bad))}")
    args.filename_regex_c = re.compile(args.filename_regex) if args.filename_regex else None
    return args


REPORT_FIELDS = ["image", "method", "n_detections", "lat", "lon", "agl", "yaw", "pitch", "roll",
                 "fx", "fy", "cx", "cy", "width", "height", "timestamp"]


def write_report(path, metas, det_counts):
    with open(path, "w", newline="") as fh:
        cols = REPORT_FIELDS + [f"{k}_source" for k in REPORT_FIELDS[3:]] + ["notes"]
        w = csv.writer(fh)
        w.writerow(cols)
        for m in sorted(metas, key=lambda m: m.name):
            row = [m.name, m.method or "skipped", det_counts.get(m.name, 0)]
            for k in REPORT_FIELDS[3:]:
                v = m.get(k)
                row.append(v.isoformat() if isinstance(v, datetime) else
                           (f"{v:.8f}" if isinstance(v, float) and k in ("lat", "lon") else
                            (f"{v:.4f}" if isinstance(v, float) else v)))
            row += [m.sources.get(k, "") for k in REPORT_FIELDS[3:]]
            row.append("; ".join(m.notes))
            w.writerow(row)


def main(argv=None):
    args = parse_args(argv)
    os.makedirs(args.outdir, exist_ok=True)

    grouped = load_and_group_annotations(args.json, args.class_filter, args.score_threshold)
    image_index = build_image_index(args.imagedir)
    csv_rows = load_metadata_csv(args.metadata_csv, args.csv_pitch_convention,
                                 args.csv_altitude_is_agl) if args.metadata_csv else {}
    dem = DemSurface(args.dem) if args.dem else None

    names = set(grouped)
    if args.footprint_scope == "all":
        # the run's images only: CSV rows are metadata lookups, unless there is no image folder
        names |= set(image_index) if args.imagedir else set(csv_rows)

    metas, missing_images = {}, []
    t0, todo = time.time(), sorted(names)
    print(f"Reading metadata for {len(todo)} image(s) ({len(image_index)} found under --imagedir)", flush=True)
    for i, name in enumerate(todo, 1):
        if i % 250 == 0:
            print(f"  ... {i}/{len(todo)} images ({time.time() - t0:.0f}s)", flush=True)
        path = image_index.get(name)
        row = csv_rows.get(name)
        if path is None and row is None:
            if name in grouped:
                missing_images.append(name)
            continue
        fn = parse_filename(name, args.filename_regex_c, args.filename_timestamp_format)
        metas[name] = resolve_image(name, path, row, fn, args)
    print(f"Read metadata in {time.time() - t0:.0f}s", flush=True)

    if args.yaw_from_track:
        fill_yaw_from_track(list(metas.values()))
    for m in metas.values():
        finalize_assumptions(m, args)
        if m.method == "ray":
            m._R = _rot(m.get("yaw"), m.get("pitch"), m.get("roll"))

    t0 = time.time()
    # detections
    points, polys, det_counts, dropped = [], [], defaultdict(int), 0
    for name, anns in grouped.items():
        m = metas.get(name)
        if m is None or m.method is None:
            if name not in missing_images:
                missing_images.append(name)
            continue
        for ann in anns:
            W, H = m.get("width"), m.get("height")
            uv = polygon_anchor_px(ann["_poly_px"], W, H) if "_poly_px" in ann else None
            u, v = uv if uv else bbox_center_px(ann["bounding_box"], W, H)
            ll = project_pixel(m, u, v, args, dem)
            if ll is None:
                dropped += 1
                continue
            det_counts[name] += 1
            cls = str(ann.get("class", ann.get("label")))
            points.append({"geometry": Point(ll[0], ll[1]), "source_img": name,
                           "score": ann.get("score", 1.0), "class": cls, "method": m.method})
            if "_poly_px" in ann:
                ring = []
                for x, y in ann["_poly_px"]:
                    q = project_pixel(m, max(0.0, min(x, W)), max(0.0, min(y, H)), args, dem)
                    if q is None:
                        ring = None
                        break
                    ring.append(q)
                if ring and len(ring) >= 3:
                    g = Polygon(ring).buffer(0)
                    if not g.is_empty:
                        polys.append({"geometry": g, "source_img": name, "score": ann.get("score", 1.0),
                                      "class": cls, "method": m.method})
    if dropped:
        warn(f"{dropped} detection(s) could not be projected (ray above horizon or > {MAX_OFFSET_M:g} m)")
    if missing_images:
        warn(f"{len(missing_images)} image(s) missing, unreadable or without usable metadata:")
        for name in sorted(missing_images):
            notes = "; ".join(metas[name].notes) if name in metas else "not found"
            print(f"  - {name}: {notes}", file=sys.stderr)

    t0 = stage(f"Placed {len(points)} detection(s) and {len(polys)} outline(s)", t0)
    # footprints
    footprints = []
    for m in metas.values():
        if m.method is None or (args.footprint_scope == "annotated" and m.name not in grouped):
            continue
        fp = image_footprint(m, args, dem)
        if fp is not None and not fp.is_empty:
            footprints.append({"geometry": fp, "source_img": m.name, "method": m.method})
        else:
            m.notes.append("footprint not computed (part of the image above the horizon?)")

    all_geoms = [p["geometry"] for p in points] + [f["geometry"] for f in footprints]
    gpkg_path = os.path.join(args.outdir, "output.gpkg")
    if os.path.exists(gpkg_path):
        os.remove(gpkg_path)  # layers from an older run must not linger

    if not all_geoms:
        warn("no detections or footprints survived -- writing empty layers.")
        empty_gdf(["cell_id", "geometry", "detection_count", "spray_decision", "area_m2",
                   "grid_col", "grid_row", "grid_epsg", "grid_cell_m"]) \
            .to_file(gpkg_path, layer="spray_zones", driver="GPKG")
        empty_gdf(["geometry", "source_img", "score", "class", "method"]) \
            .to_file(gpkg_path, layer="detections", driver="GPKG")
        empty_gdf(["geometry", "name", "source", "area_m2"]) \
            .to_file(gpkg_path, layer="farm_boundary", driver="GPKG")
        empty_gdf(["geometry", "spray_decision", "cell_count", "area_m2"]) \
            .to_file(gpkg_path, layer="spray_area", driver="GPKG")
        empty_gdf(["geometry", "name", "area_m2"]).to_file(gpkg_path, layer="no_spray_area", driver="GPKG")
        empty_gdf(["geometry", "source_img", "method", "area_m2"]) \
            .to_file(gpkg_path, layer="image_footprints", driver="GPKG")
        write_report(os.path.join(args.outdir, "geolocation_report.csv"), metas.values(), det_counts)
        print(f"Wrote GeoPackage: {gpkg_path}")
        return

    t0 = stage(f"Computed {len(footprints)} image footprint(s)", t0)
    utm = local_crs(all_geoms)
    pts_utm = gpd.GeoDataFrame(points, geometry="geometry", crs=OUT_CRS).to_crs(utm) if points \
        else empty_gdf(["geometry", "source_img", "score", "class", "method"]).to_crs(utm)

    polys_utm = gpd.GeoDataFrame(polys, geometry="geometry", crs=OUT_CRS).to_crs(utm) if polys else None
    if polys_utm is not None:
        import shapely
        # segmentation masks are pixel staircases; 5 mm keeps the shape (~0.4 % area) and
        # cuts the vertex count ~25x, which is what makes the layer loadable in a map
        polys_utm["geometry"] = [shapely.make_valid(shapely.simplify(g, POLY_SIMPLIFY_M, preserve_topology=True)).buffer(0)
                                 for g in polys_utm.geometry]
    want_patches = args.weed_patches == "on"
    if polys_utm is None or not want_patches:
        weed_union = None
    elif args.patch_merge == "vote":
        fps_utm = gpd.GeoSeries([f["geometry"] for f in footprints], crs=OUT_CRS).to_crs(utm) if footprints else []
        weed_union = merge_patches_vote(list(zip(polys_utm.geometry, polys_utm["source_img"])),
                                        list(zip(fps_utm, [f["source_img"] for f in footprints])),
                                        args.vote_threshold)
    else:
        weed_union = unary_union(list(polys_utm.geometry))
    if args.spray_metric == "area" and args.weed_patches == "off":
        raise SystemExit("--spray-metric area needs --weed-patches on")
    if args.spray_metric == "area" and weed_union is None:
        raise SystemExit("--spray-metric area needs polygon detections ('points' or 'segmentation')")
    t0 = stage("Prepared detection outlines" + (" and merged weed patches" if weed_union is not None else ""), t0)
    boundary_utm, boundary_src = build_boundary(args, points, footprints, utm)
    clip = boundary_utm is not None and boundary_src != "detections_convex_hull" and not args.no_clip_grid
    cells = build_grid(list(pts_utm.geometry), boundary_utm, clip,
                       args.grid_width * M_PER_FT, args.grid_height * M_PER_FT)

    if cells:
        gcells = gpd.GeoDataFrame(cells, geometry="geometry", crs=utm)
        gcells["grid_epsg"] = utm.to_epsg()
        gcells["grid_cell_m"] = f"{args.grid_width * M_PER_FT:.4f}x{args.grid_height * M_PER_FT:.4f}"
        if len(pts_utm):
            j = gpd.sjoin(pts_utm, gcells, how="inner", predicate="intersects")
            j = j[~j.index.duplicated(keep="first")]  # a point on a shared edge counts once
            counts = j.groupby("cell_id").size()
        else:
            counts = {}
        gcells["detection_count"] = gcells["cell_id"].map(counts).fillna(0).astype(int)
        gcells["area_m2"] = gcells.geometry.area.round(2)
        if weed_union is not None:
            gcells["weed_area_m2"] = gcells.geometry.intersection(weed_union).area.round(3)
            gcells["weed_fraction"] = (gcells["weed_area_m2"] / gcells.geometry.area).round(4)
        if args.spray_metric == "area":
            pct = gcells["weed_fraction"] * 100.0
            if args.spray_mode == "binary":
                gcells["spray_decision"] = pct.apply(
                    lambda x: "Yes" if x > 0 and x >= args.min_weed_percent else "No")
            else:
                gcells["spray_decision"] = pct.apply(
                    lambda x: spray_decision_custom(x, args.spray_levels, args.spray_thresholds))
        elif args.spray_mode == "binary":
            gcells["spray_decision"] = gcells["detection_count"].apply(spray_decision_binary)
        else:
            gcells["spray_decision"] = gcells["detection_count"].apply(
                lambda c: spray_decision_custom(c, args.spray_levels, args.spray_thresholds))
    else:
        gcells = empty_gdf(["cell_id", "geometry", "detection_count", "spray_decision", "area_m2",
                   "grid_col", "grid_row", "grid_epsg", "grid_cell_m"]).to_crs(utm)

    # application rates: only when asked for, so a v1/v2 command line keeps its columns
    rates = rate_table(args)
    rate_cols = []
    if rates is not None:
        unknown = sorted(set(gcells["spray_decision"]) - set(rates)) if len(gcells) else []
        if unknown:
            warn(f"no rate for decision(s) {unknown}; their rate is left empty")
        gcells["rate_fraction"] = gcells["spray_decision"].map(lambda d: (rates.get(d) or (None, None))[0])
        rate_cols = ["rate_fraction"]
        if all(rv is not None for _, rv in rates.values()):
            gcells["rate"] = gcells["spray_decision"].map(lambda d: (rates.get(d) or (None, None))[1])
            gcells["volume"] = (gcells["rate"] * gcells.geometry.area / RATE_UNIT_M2[args.rate_unit]).round(4)
            gcells["rate_unit"] = args.rate_unit
            rate_cols += ["rate", "volume", "rate_unit"]
        else:
            warn("--rate-mode fraction without --label-rate: only rate_fraction is written (no rate/volume)")

    t0 = stage(f"Built field outline and {len(gcells)} grid cell(s)", t0)
    # spray / no-spray areas
    spray_rows = []
    sprayed = gcells[gcells["spray_decision"] != "No"] if len(gcells) else gcells
    for decision, grp in (sprayed.groupby("spray_decision") if len(sprayed) else []):
        geom = unary_union(list(grp.geometry))
        row = {"geometry": geom, "spray_decision": decision,
               "cell_count": len(grp), "area_m2": round(geom.area, 2)}
        if "volume" in gcells.columns:
            row["rate"] = rates[decision][1] if decision in rates else None
            row["volume"] = round(float(grp["volume"].sum()), 4)
            row["rate_unit"] = args.rate_unit
        spray_rows.append(row)
    spray_union = unary_union([r["geometry"] for r in spray_rows]) if spray_rows else None
    if boundary_utm is not None and clip:
        no_spray = boundary_utm.difference(spray_union) if spray_union is not None else boundary_utm
    else:
        no_cells = gcells[gcells["spray_decision"] == "No"] if len(gcells) else gcells
        no_spray = unary_union(list(no_cells.geometry)) if len(no_cells) else None
    no_spray_rows = [] if no_spray is None or no_spray.is_empty else \
        [{"geometry": no_spray, "name": "no_spray", "area_m2": round(no_spray.area, 2)}]

    def out(rows, cols):
        if not rows:
            return empty_gdf(cols)
        return gpd.GeoDataFrame(rows, geometry="geometry", crs=utm).to_crs(OUT_CRS)

    cell_cols = ["cell_id", "detection_count", "spray_decision", "area_m2",
                 "grid_col", "grid_row", "grid_epsg", "grid_cell_m"] + \
        (["weed_area_m2", "weed_fraction"] if "weed_fraction" in gcells.columns else []) + rate_cols
    gdf_cells = gcells.to_crs(OUT_CRS)[cell_cols + ["geometry"]] \
        if len(gcells) else empty_gdf(["cell_id", "geometry", "detection_count", "spray_decision", "area_m2",
                   "grid_col", "grid_row", "grid_epsg", "grid_cell_m"])
    if polys:
        gdf_polys = polys_utm.to_crs(OUT_CRS)
        gdf_polys["area_m2"] = polys_utm.geometry.area.round(3).values
        if weed_union is not None:
            merged = [g for g in (getattr(weed_union, "geoms", None) or [weed_union])]
            gdf_patches = out([{"geometry": g, "area_m2": round(g.area, 3)} for g in merged if not g.is_empty],
                              ["geometry", "area_m2"])
        else:
            gdf_patches = None
    else:
        gdf_polys = gdf_patches = None
    gdf_points = gpd.GeoDataFrame(points, geometry="geometry", crs=OUT_CRS) if points \
        else empty_gdf(["geometry", "source_img", "score", "class", "method"])
    gdf_boundary = out([{"geometry": boundary_utm, "name": "farm_boundary", "source": boundary_src,
                         "area_m2": round(boundary_utm.area, 2)}] if boundary_utm is not None else [],
                       ["geometry", "name", "source", "area_m2"])
    gdf_spray = out(spray_rows, ["geometry", "spray_decision", "cell_count", "area_m2"]
                    + (["rate", "volume", "rate_unit"] if "volume" in gcells.columns else []))
    gdf_nospray = out(no_spray_rows, ["geometry", "name", "area_m2"])
    gdf_fp = gpd.GeoDataFrame(footprints, geometry="geometry", crs=OUT_CRS) if footprints \
        else empty_gdf(["geometry", "source_img", "method"])
    if len(gdf_fp):
        gdf_fp["area_m2"] = gdf_fp.to_crs(utm).geometry.area.round(2)

    t0 = stage("Built spray / no-spray areas", t0)
    gdf_cells.to_file(gpkg_path, layer="spray_zones", driver="GPKG")
    gdf_points.to_file(gpkg_path, layer="detections", driver="GPKG")
    gdf_boundary.to_file(gpkg_path, layer="farm_boundary", driver="GPKG")
    gdf_spray.to_file(gpkg_path, layer="spray_area", driver="GPKG")
    gdf_nospray.to_file(gpkg_path, layer="no_spray_area", driver="GPKG")
    gdf_fp.to_file(gpkg_path, layer="image_footprints", driver="GPKG")
    if gdf_polys is not None:
        gdf_polys.to_file(gpkg_path, layer="detection_polygons", driver="GPKG")
    if gdf_patches is not None:
        gdf_patches.to_file(gpkg_path, layer="weed_patches", driver="GPKG")
    legend = legend_rows(args, gcells, rates)
    try:
        import pandas as pd
        import pyogrio
        pyogrio.write_dataframe(pd.DataFrame(legend), gpkg_path, layer="spray_legend", driver="GPKG")
    except Exception as e:  # cosmetic: a viewer falls back to the run settings
        warn(f"could not write the spray_legend table: {e}")
    write_report(os.path.join(args.outdir, "geolocation_report.csv"), metas.values(), det_counts)

    methods = defaultdict(int)
    for m in metas.values():
        methods[m.method or "skipped"] += 1
    assumed_yaw = sum(1 for m in metas.values() if m.sources.get("yaw", "").startswith("assumed"))
    print(f"Wrote GeoPackage: {gpkg_path}")
    print(f"  spray_zones      : {len(gdf_cells)} cells")
    print(f"  detections       : {len(gdf_points)} points")
    print(f"  farm_boundary    : {len(gdf_boundary)} polygon(s) [{boundary_src}]")
    print(f"  spray_area       : {len(gdf_spray)} polygon(s)")
    print(f"  no_spray_area    : {len(gdf_nospray)} polygon(s)")
    print(f"  image_footprints : {len(gdf_fp)} polygon(s)")
    if gdf_polys is not None:
        print(f"  detection_polygons: {len(gdf_polys)} polygon(s)")
    if gdf_patches is not None:
        print(f"  weed_patches     : {len(gdf_patches)} merged, {weed_union.area:.1f} m2")
    print(f"  geolocation      : " + ", ".join(f"{k}={v}" for k, v in sorted(methods.items())))
    if "volume" in gcells.columns and len(gcells):
        vu = RATE_VOLUME_UNIT[args.rate_unit]
        total = float(gcells["volume"].sum())
        print(f"  spray volume     : {total:.2f} {vu} total")
        for row in legend[1:]:
            print(f"    {row['spray_decision']:<14}: {row['cell_count']} cell(s), "
                  f"rate {row['rate']:g} {args.rate_unit}, {row['volume']:.2f} {vu}")
        if args.label_rate:
            blanket = args.label_rate * float(gcells.geometry.area.sum()) / RATE_UNIT_M2[args.rate_unit]
            saved = 100.0 * (1 - total / blanket) if blanket > 0 else 0.0
            print(f"  blanket spraying : {blanket:.2f} {vu} at {args.label_rate:g} {args.rate_unit} "
                  f"over all {len(gcells)} cell(s) -> {saved:.1f}% saved")
    if assumed_yaw:
        warn(f"{assumed_yaw} image(s) had no yaw; 0 (image top = north) was assumed -- "
             f"see geolocation_report.csv, or use --yaw-from-track / --require-yaw")


if __name__ == "__main__":
    main()
