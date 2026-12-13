#!/usr/bin/env python3
"""
estimate_camera_from_overlap.py

Estimates, from the images themselves, the two camera values that
WeedyRice-RGBMS-DB does not provide:
  focal length (px)  -- for the aligned images (not the native camera frame)
  yaw (deg)          -- which way the top of each image points

How: consecutive frames of a flight line overlap. Matching features between
frame i and i+1 gives the image shift (px) of the ground. The GPS positions give
the distance the drone moved (m) and its course. Then, for a nadir camera over
flat ground,
    ground sampling distance  GSD = distance_m / shift_px
    focal length              fx  = AGL / GSD
    motion bearing in image   b   = atan2(-dx, dy)   (0 = towards image top)
    yaw                       yaw = course - b
fx is the median over all pairs (one value for the camera); yaw is per image
(circular mean of its two neighbouring pairs).

Input  : metadata CSV with filename, latitude, longitude, agl[, timestamp]
         (geo_metadata.csv from weedyrice_to_yolo.py) + the image folder
Output : the same CSV with fx, fy, yaw columns added (for generate_geopackage.py
         --metadata-csv), and <out>_pairs.csv with every pair's measurement.

  python estimate_camera_from_overlap.py --metadata weedyrice_yolo/geo_metadata.csv \
      --images weedyrice_yolo/images/holdout --out geo_metadata_cam.csv
"""
import argparse
import csv
import math
import os
import re
import sys
from collections import defaultdict
from datetime import datetime

import cv2
import numpy as np
from pyproj import Geod

GEOD = Geod(ellps="WGS84")
FRAME_RX = re.compile(r"_(\d{2})_(\d{2})_(\d{4})_lat_", re.IGNORECASE)  # HH_MM_NNNN in WeedyRice names
IMG_EXTS = (".jpg", ".jpeg", ".png", ".tif", ".tiff")


def circ_mean(angles):
    s = sum(math.sin(math.radians(a)) for a in angles)
    c = sum(math.cos(math.radians(a)) for a in angles)
    return math.degrees(math.atan2(s, c)) % 360.0


def circ_diff(a, b):
    return (a - b + 180.0) % 360.0 - 180.0


def load_rows(path):
    with open(path, newline="", encoding="utf-8-sig") as fh:
        r = csv.DictReader(fh)
        fields = r.fieldnames
        rows = list(r)
    low = {f.lower(): f for f in fields}
    need = {"filename": ["filename", "image", "image_name", "file"],
            "lat": ["latitude", "lat"], "lon": ["longitude", "lon", "lng"],
            "agl": ["agl", "agl_m", "relative_altitude", "above_ground_altitude"]}
    col = {}
    for k, al in need.items():
        for a in al:
            if a in low:
                col[k] = low[a]
                break
        if k not in col:
            raise SystemExit(f"{path}: missing a '{k}' column (one of {al})")
    col["timestamp"] = next((low[a] for a in ("timestamp", "datetime", "time") if a in low), None)
    col["tile_x0"] = low.get("tile_x0")
    col["tile_y0"] = low.get("tile_y0")
    return fields, rows, col


def sort_key(row, col):
    name = row[col["filename"]]
    ts = row.get(col["timestamp"]) if col["timestamp"] else None
    m = FRAME_RX.search(name)
    frame = int(m.group(3)) if m else -1
    try:
        t = datetime.fromisoformat(ts) if ts else None
    except ValueError:
        t = None
    return (t.date().isoformat() if t else "", frame if frame >= 0 else 0, t.isoformat() if t else "", name)


def load_gray(path, max_width):
    img = cv2.imread(path, cv2.IMREAD_GRAYSCALE)
    if img is None:
        return None, 1.0
    s = 1.0
    if max_width and img.shape[1] > max_width:
        s = max_width / img.shape[1]
        img = cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA)
    return img, s


def match_shift(a, b, orb, min_inliers):
    """Image displacement (px, in a's coordinates) of the ground at a's centre, frame a -> b."""
    ka, da = orb.detectAndCompute(a, None)
    kb, db = orb.detectAndCompute(b, None)
    if da is None or db is None or len(ka) < min_inliers or len(kb) < min_inliers:
        return None
    bf = cv2.BFMatcher(cv2.NORM_HAMMING)
    pairs = bf.knnMatch(da, db, k=2)
    good = [m for m, n in (p for p in pairs if len(p) == 2) if m.distance < 0.75 * n.distance]
    if len(good) < min_inliers:
        return None
    pa = np.float32([ka[m.queryIdx].pt for m in good])
    pb = np.float32([kb[m.trainIdx].pt for m in good])
    A, inl = cv2.estimateAffinePartial2D(pa, pb, method=cv2.RANSAC, ransacReprojThreshold=3.0,
                                         maxIters=5000, confidence=0.999)
    if A is None or inl is None or int(inl.sum()) < min_inliers:
        return None
    h, w = a.shape[:2]
    c = np.array([w / 2.0, h / 2.0, 1.0])
    dx, dy = (A @ c) - c[:2]
    scale = math.hypot(A[0, 0], A[1, 0])
    rot = math.degrees(math.atan2(A[1, 0], A[0, 0]))
    return dx, dy, int(inl.sum()), len(good), scale, rot


def main():
    ap = argparse.ArgumentParser(description="Estimate focal length and yaw from consecutive-frame overlap")
    ap.add_argument("--metadata", required=True, help="CSV with filename, latitude, longitude, agl[, timestamp]")
    ap.add_argument("--images", required=True, help="Folder with the images (searched recursively)")
    ap.add_argument("--out", required=True, help="Output CSV (input columns + fx, fy, yaw)")
    ap.add_argument("--min-move-m", type=float, default=1.0, help="Skip pairs closer than this (default 1 m)")
    ap.add_argument("--max-gap-s", type=float, default=10.0, help="Skip pairs further apart in time (default 10 s)")
    ap.add_argument("--min-inliers", type=int, default=40)
    ap.add_argument("--max-width", type=int, default=1280, help="Downscale for matching (default 1280 px)")
    ap.add_argument("--max-rotation-deg", type=float, default=10.0,
                    help="Skip pairs whose images rotate more than this (turns)")
    ap.add_argument("--fx", type=float, help="Use this focal length (px) instead of estimating it")
    ap.add_argument("--window", type=int, default=4, help="Pairs either side used to smooth yaw (default 4)")
    ap.add_argument("--line-turn-deg", type=float, default=20.0,
                    help="Course change that starts a new flight line (default 20 deg)")
    a = ap.parse_args()

    fields, rows, col = load_rows(a.metadata)
    if col["tile_x0"]:
        rows_full = [r for r in rows if str(r.get(col["tile_x0"], "0")) in ("0", "") and
                     str(r.get(col["tile_y0"], "0")) in ("0", "")]
        if len(rows_full) < len(rows):
            print(f"Note: {len(rows) - len(rows_full)} tile rows ignored; use full images", file=sys.stderr)
        rows = rows_full
    idx = {}
    for root, _, files in os.walk(a.images):
        for f in files:
            if f.lower().endswith(IMG_EXTS):
                idx[f] = os.path.join(root, f)
    present = [r for r in rows if r[col["filename"]] in idx]
    if len(present) < 2:
        raise SystemExit("fewer than two metadata rows have an image in --images")
    present.sort(key=lambda r: sort_key(r, col))

    orb = cv2.ORB_create(nfeatures=5000, fastThreshold=10)
    pairs, img_cache = [], {}
    shapes = {}

    def get(name):
        if name not in img_cache:
            img_cache.clear() if len(img_cache) > 4 else None
            img, s = load_gray(idx[name], a.max_width)
            img_cache[name] = (img, s)
            if img is not None:
                shapes[name] = (round(img.shape[1] / s), round(img.shape[0] / s))
        return img_cache[name]

    for r1, r2 in zip(present, present[1:]):
        n1, n2 = r1[col["filename"]], r2[col["filename"]]
        k1, k2 = sort_key(r1, col), sort_key(r2, col)
        if k1[0] != k2[0]:
            continue  # different survey
        if col["timestamp"]:
            try:
                dt = abs((datetime.fromisoformat(r2[col["timestamp"]]) -
                          datetime.fromisoformat(r1[col["timestamp"]])).total_seconds())
                if dt > a.max_gap_s:
                    continue
            except (ValueError, TypeError):
                pass
        lat1, lon1, lat2, lon2 = (float(r1[col["lat"]]), float(r1[col["lon"]]),
                                  float(r2[col["lat"]]), float(r2[col["lon"]]))
        course, _, dist = GEOD.inv(lon1, lat1, lon2, lat2)
        if dist < a.min_move_m:
            continue
        g1, s1 = get(n1)
        g2, s2 = get(n2)
        if g1 is None or g2 is None:
            continue
        res = match_shift(g1, g2, orb, a.min_inliers)
        if res is None:
            continue
        dx, dy, inl, ngood, scale, rot = res
        dx, dy = dx / s1, dy / s1  # back to full-resolution pixels
        if abs(rot) > a.max_rotation_deg:
            continue
        shift = math.hypot(dx, dy)
        if shift < 5:
            continue
        agl = (float(r1[col["agl"]]) + float(r2[col["agl"]])) / 2.0
        gsd = dist / shift
        beta = math.degrees(math.atan2(-dx, dy)) % 360.0
        yaw = (course - beta) % 360.0
        pairs.append({"image_a": n1, "image_b": n2, "distance_m": dist, "course_deg": course % 360.0,
                      "shift_px": shift, "dx_px": dx, "dy_px": dy, "gsd_m": gsd, "fx_px": agl / gsd,
                      "motion_bearing_in_image_deg": beta, "yaw_deg": yaw, "inliers": inl,
                      "matches": ngood, "scale": scale, "rotation_deg": rot, "agl_m": agl})

    if not pairs:
        raise SystemExit("no frame pair could be matched; check that consecutive frames overlap")

    fxs = np.array([p["fx_px"] for p in pairs])
    med = float(np.median(fxs))
    keep = np.abs(fxs - med) <= 3 * 1.4826 * np.median(np.abs(fxs - med)) + 1e-9
    fx = a.fx if a.fx else float(np.median(fxs[keep]))
    q1, q3 = np.percentile(fxs[keep], [25, 75])

    # Smooth along straight flight lines: pairs whose course stays within --line-turn-deg
    # of the previous pair belong to the same line; each image takes the circular mean of
    # the pair yaws within +-window pairs on its line (GPS noise over a few metres of
    # baseline is the main error, and the camera yaw is steady along a line).
    lines, cur = [], [pairs[0]]
    for prev, p in zip(pairs, pairs[1:]):
        same = (p["image_a"] == prev["image_b"] and
                abs(circ_diff(p["course_deg"], prev["course_deg"])) <= a.line_turn_deg)
        if same:
            cur.append(p)
        else:
            lines.append(cur)
            cur = [p]
    lines.append(cur)
    yaw_votes = defaultdict(list)
    for ln in lines:
        for i, p in enumerate(ln):
            win = [q["yaw_deg"] for q in ln[max(0, i - a.window):i + a.window + 1]]
            sm = circ_mean(win)
            p["yaw_smoothed_deg"] = sm
            yaw_votes[p["image_a"]].append(sm)
            yaw_votes[p["image_b"]].append(sm)
    order = [r[col["filename"]] for r in present]
    yaw = {n: circ_mean(v) for n, v in yaw_votes.items()}
    # images without a matched pair: nearest estimated neighbour in the same survey
    filled = 0
    for i, n in enumerate(order):
        if n in yaw:
            continue
        for d in range(1, 6):
            for j in (i - d, i + d):
                if 0 <= j < len(order) and order[j] in yaw and \
                        sort_key(present[j], col)[0] == sort_key(present[i], col)[0]:
                    yaw[n] = yaw[order[j]]
                    filled += 1
                    break
            if n in yaw:
                break

    out_fields = fields + [f for f in ("fx", "fy", "yaw", "yaw_source") if f not in fields]
    with open(a.out, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=out_fields)
        w.writeheader()
        for r in rows:
            n = r[col["filename"]]
            r = dict(r)
            r["fx"] = f"{fx:.2f}"
            r["fy"] = f"{fx:.2f}"
            if n in yaw:
                r["yaw"] = f"{yaw[n]:.2f}"
                r["yaw_source"] = "overlap" if n in yaw_votes else "overlap (neighbour)"
            w.writerow(r)
    pairs_path = os.path.splitext(a.out)[0] + "_pairs.csv"
    with open(pairs_path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(pairs[0].keys()))
        w.writeheader()
        for p in pairs:
            w.writerow({k: (f"{v:.4f}" if isinstance(v, float) else v) for k, v in p.items()})

    W = next(iter(shapes.values()))[0] if shapes else None
    spread = [abs(circ_diff(p["yaw_deg"], yaw[p["image_a"]])) for p in pairs if p["image_a"] in yaw]
    print(f"Pairs matched: {len(pairs)} (of {len(present) - 1} consecutive), used for fx: {int(keep.sum())}")
    print(f"Focal length: {fx:.1f} px  (IQR {q1:.1f}-{q3:.1f})" + ("  [given with --fx]" if a.fx else ""))
    if W:
        print(f"  -> horizontal field of view {2 * math.degrees(math.atan(W / 2 / fx)):.1f} deg at {W} px width; "
              f"GSD at 20 m AGL {20 / fx * 100:.2f} cm/px")
    print(f"Flight lines: {len(lines)}; yaw estimated for {len(yaw_votes)} images, {filled} filled from neighbours, "
          f"{len(order) - len(yaw)} without; median pair-to-image spread {np.median(spread):.1f} deg")
    print(f"Wrote {a.out} and {pairs_path}")


if __name__ == "__main__":
    main()
