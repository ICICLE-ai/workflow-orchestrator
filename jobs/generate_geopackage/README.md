# Generate GeoPackage (v2)

Turns drone detection results (JSON) plus per-image camera metadata into a georeferenced GeoPackage: where each detected object sits on the ground, which grid cells to spray, where *not* to spray, and the outline of the flown area.

**v2 is a drop-in replacement for v1, and its defaults are v1 behaviour.** The same command lines run unchanged, take the same detections JSON, and still write `output.gpkg` with the `detections`, `spray_zones` and `farm_boundary` layers and their v1 columns, at v1's positions (less v1's flat-earth error of ~0.5 % of a detection's distance from the image centre, which is corrected). On top of that every run adds three layers and a per-image report.

The new models are opt-in, so a saved workflow keeps reproducing its earlier maps and new behaviour is always an explicit, recorded setting:

| To get | Add |
|---|---|
| Camera-ray positions from XMP/EXIF/CSV metadata (falls back to the footprint model per image) | `--geolocation auto` |
| Boundary = outline of the flown area, grid clipped to it, no-spray area computed | `--boundary-mode auto` |
| A field boundary from a file | `--boundary-file field.gpkg` (used automatically) |
| Spraying by weed area instead of detection count | `--spray-metric area` |

The `.gpkg` is the source of truth. Shapefile/GeoJSON exports are a separate conversion step elsewhere in the pipeline.

## What changed from v1

The v2 column for position model, metadata, grid and boundary applies with `--geolocation auto --boundary-mode auto`; with the defaults those behave as in v1.

| Area | v1 | v2 |
|---|---|---|
| Position model | Fixed footprint (`--fov-*-ft`) rotated by heading; pitch/roll ignored | **Ray model** when metadata allows: pixel → camera ray → yaw/pitch/roll rotation → ground (flat or `--dem`). Falls back to the v1 footprint model otherwise |
| Feet → degrees | Constant 364,000 ft/°, longitude × cos(lat): ~0.5 % error in longitude at 40° N (2 cm on a 5 m offset) | WGS84 geodesic (`pyproj.Geod`) |
| Metadata | EXIF GPS + `GPSImgDirection` only; images required | EXIF, XMP (Parrot/Pix4D `Camera:*`, DJI `drone-dji:*`), `--metadata-csv`, `--filename-regex`, CLI fallbacks. Images optional when the CSV gives width/height |
| Missing yaw | Silently 0 | 0 still assumed (v1 behaviour) but labelled in the report; `--yaw-from-track` estimates it, `--require-yaw` skips the image |
| Grid | Degrees over the detections' bounding box; a single detection gave **no cells** | Metres (local UTM), always at least one cell. Over the detections, unclipped, by default (cell edges shift slightly from v1's degree grid; the cell size in feet is the same); over the field boundary and clipped to it with a boundary file or `--boundary-mode auto`/`footprints` |
| Boundary | Convex hull of detections | Boundary file, else union of image footprints (the flown area), else detections hull |
| New layers | — | `spray_area`, `no_spray_area`, `image_footprints` |
| Lineage | — | `geolocation_report.csv`: per image, every value used and where it came from |

## Usage

```bash
# v1 command, unchanged: v1 output (see run.sh for the OSC demo invocation)
python generate_geopackage.py \
    --json annotations.json --outdir out --imagedir images \
    --fov-width-ft 29 --fov-height-ft 22 --spray-mode binary --class-filter weed

# DJI or Parrot images: the ray model from their XMP, boundary = flown area
python generate_geopackage.py --json annotations.json --outdir out --imagedir images \
    --geolocation auto --boundary-mode auto

# with a field boundary and 5 m cells
python generate_geopackage.py --json annotations.json --outdir out --imagedir images \
    --geolocation auto --boundary-file field.geojson --grid-width 16.4 --grid-height 16.4

# metadata from a CSV instead of EXIF (images only needed if the CSV lacks width/height)
python generate_geopackage.py --json annotations.json --outdir out \
    --metadata-csv flight_log.csv --imagedir images --geolocation auto

# metadata in the filename, yaw from the flight track (e.g. datasets with stripped EXIF)
python generate_geopackage.py --json annotations.json --outdir out --imagedir images \
    --geolocation auto \
    --filename-regex '_(?P<lat>-?\d+\.\d+)_(?P<lon>-?\d+\.\d+)_(?P<agl>\d+\.\d+)' \
    --yaw-from-track --hfov-deg <your camera's horizontal FOV>
```

## Arguments

v1 arguments are unchanged except that `--imagedir` is now optional when `--metadata-csv` is given, and `--fov-width-ft`/`--fov-height-ft` default to 29/22 only for the footprint model.

| Argument | Default | Description |
|---|---|---|
| `--json` | *required* | Detections JSON |
| `--outdir` | *required* | Output directory |
| `--imagedir` | — | Source images, searched recursively |
| `--grid-width`, `--grid-height` | `30` | Cell size in feet |
| `--fov-width-ft`, `--fov-height-ft` | `29`, `22` | Ground footprint for the footprint model. If given together with a known AGL, they also calibrate the focal length for the ray model |
| `--gps-offset-x-ft`, `--gps-offset-y-ft` | `0` | GPS antenna to optical centre, in the image frame (x right, y top) |
| `--spray-mode`, `--spray-levels`, `--spray-thresholds` | `binary` | As in v1 |
| `--score-threshold` | `0.3` | As in v1 |
| `--class-filter` | `weed` | As in v1; `all` keeps every class |
| **Metadata** | | |
| `--metadata-csv` | — | Per-image metadata (columns below) |
| `--metadata-priority` | `csv,xmp,exif,filename`; `csv,exif,filename` with `--geolocation footprint` | Which source wins, per field. The footprint model reads only yaw from XMP, and v1 read yaw from EXIF, so XMP is left out there by default |
| `--csv-pitch-convention` | `nadir-zero` | Meaning of a CSV `pitch` column; `horizon-zero` = DJI style (−90 = straight down) |
| `--csv-altitude-is-agl` | off | Use a generic CSV `altitude` column as height above ground |
| `--filename-regex` | — | Named groups `lat`, `lon`, `agl`, `yaw`, `timestamp` |
| `--filename-timestamp-format` | — | `strptime` format for the `timestamp` group |
| `--yaw-from-track` | off | Missing yaw ← course between neighbouring frames (sorted by time, else name) |
| `--yaw-offset-deg` | `0` | Added to every yaw (camera mounted rotated relative to the heading) |
| `--require-yaw` | off | Skip images without yaw instead of assuming 0 |
| `--agl-m` | — | Fallback height above ground, m |
| `--focal-length-px` | — | Fallback focal length, px |
| `--focal-length-mm` + `--sensor-width-mm` [`--sensor-height-mm`] | — | Fallback intrinsics from lens and sensor size |
| `--hfov-deg` | — | Fallback horizontal field of view |
| `--default-pitch-deg`, `--default-roll-deg` | `0` | Used when pitch/roll are unknown (0 = nadir) |
| **Geometry and outputs** | | |
| `--geolocation` | `footprint` | `footprint` (v1), `auto` (ray if possible, else footprint), `ray` (images that can't be ray-cast are skipped) |
| `--dem` | — | DEM GeoTIFF (projected CRS, metres); needs `rasterio` |
| `--boundary-file` | — | Field boundary in any OGR format |
| `--boundary-mode` | `file` with `--boundary-file`, else `detections` | `detections` (v1): hull of the detections, grid over them, unclipped. `auto`: file > image footprints > detections hull. `footprints`, `file`: force one |
| `--boundary-hull` | off | Convex hull of the footprints instead of their exact union |
| `--no-clip-grid` | off | v1 grid: over the detections only, not clipped |
| `--footprint-scope` | `all` | Footprints for the run's images: every image under `--imagedir` plus those with detections (CSV rows only without `--imagedir`; otherwise they are metadata lookups), or only images with detections |

## Segmentation input and weed patches (v2.1)

The detections JSON can also be the Workflow Studio segmentation format, `{"annotation_type": "segmentation", "annotations": {"<image>": [{"label", "score", "points": [{"x","y"}]}]}}`, or a flat list whose entries carry `points`/`segmentation` polygons. `bounding_box` is then optional, and two things change:

- The point in `detections` is placed at a point guaranteed to be inside the polygon, not at the box centre.
- Every polygon is projected vertex by vertex with the same geometry as the points. Straight image edges stay straight on flat ground, so no densifying is needed.

| Option | Default | Description |
|---|---|---|
| `--spray-metric` | `count` | `count` (v1): detections per cell. `area`: share of the cell covered by `weed_patches`. Use `area` for patch-like targets and overlapping imagery, where counting points counts the same patch once per frame |
| `--min-weed-percent` | `1` | `area` + `binary`: spray a cell from this weed % up |
| `--spray-thresholds` | — | Now floats; in `area` mode they are weed % per band |
| `--weed-patches` | `on` | Build `weed_patches` (and per-cell `weed_area_m2`/`weed_fraction`) whenever detections are polygons. `off` skips the merge to save time on very large count runs |
| `--patch-merge` | `vote` | `vote`: ground is weed if at least `--vote-threshold` of the images covering it detected weed there. `union`: anything any image detected |
| `--vote-threshold` | `0.5` | Share of covering images that must agree |

Extra layers when polygons are present:

| Layer | Geometry | Columns |
|---|---|---|
| `detection_polygons` | Polygon | One per detection per image: `source_img`, `score`, `class`, `method`, `area_m2` |
| `weed_patches` | Polygon | Merged patches after voting: `area_m2` (polygon detections only) |

`spray_zones` gains `weed_area_m2` and `weed_fraction` columns.

Majority voting matters with 70–80 % forward overlap: each patch is seen in 3–5 frames. A plain union of those slightly misregistered views grows every patch by the registration error, and keeps every one-off false detection. In a synthetic end-to-end test, voting raised patch IoU from 0.77 (union) to 0.92.

## Application rates and spray volume

Optional. Without these flags no rate columns are written, and old command lines behave as before.

In Workflow Studio the rates are **not** set here: the GeoPackage step only assigns each cell a spray level, and the Flight Plan step sets the rate per level (`generate_flight_plan.py --level-rates`). These flags are for running this script on its own, when you want the rates and volumes inside the GeoPackage.

| Argument | Values | Default | |
|---|---|---|---|
| `--spray-rates` | one number per `--spray-levels` entry | none | needs `--spray-mode custom` |
| `--rate-mode` | `fraction`, `absolute` | `fraction` | `fraction`: rates are shares of `--label-rate`; `absolute`: rates in `--rate-unit` |
| `--label-rate` | number | highest rate (`absolute`) | full/blanket rate; also the baseline for the reported saving. In binary mode, the rate for sprayed cells |
| `--rate-unit` | `gal/acre`, `L/ha` | `gal/acre` | volumes are in gallons or litres |

With `--spray-metric area`, the `--spray-thresholds` are minimum **% cover** (`0.01` = any weed); with `count`, they are detections per cell. The ECPA paper's configuration:

```bash
--spray-metric area --spray-mode custom \
--spray-levels Low Medium High --spray-thresholds 0.01 25 50 \
--spray-rates 1 3 5 --rate-mode absolute --rate-unit gal/acre --label-rate 5 \
--patch-merge vote --vote-threshold 0.5
```

The script refuses these settings:
- `--spray-rates` without `--spray-mode custom`;
- a number of rates that differs from the number of levels;
- `--rate-mode absolute` without rates;
- thresholds that don't increase, when rates are given. Without rates this is only a warning, as before.

Outputs:
- `spray_zones` gains `rate_fraction`, `rate`, `volume` and `rate_unit`;
- `spray_area` gains `rate`, `volume` and `rate_unit`;
- a non-spatial `spray_legend` table holds one row per decision (No first): `threshold_min`/`threshold_max`, `metric`, `rate`, `rate_unit`, `cell_count`, `area_m2`, `volume`. The map viewer builds its legend from it;
- the log prints the total volume per level and overall, and the saving against blanket spraying at `--label-rate` over every grid cell.

With `--rate-mode fraction` and no `--label-rate`, only `rate_fraction` is written.

## Where each value comes from

For every field, the first source in `--metadata-priority` that has a value wins (with `--geolocation footprint`, XMP is not in the default order); then CLI fallbacks; then a labelled assumption. Every choice is written to `geolocation_report.csv` (`<field>_source` columns), and nothing missing is silently turned into zero.

| Field | Sources (in default order) | If still missing |
|---|---|---|
| Latitude, longitude | CSV · EXIF GPS · filename | Image skipped (listed on stderr) |
| Height above ground (AGL) | CSV · XMP `Camera:AboveGroundAltitude` / `drone-dji:RelativeAltitude` · filename · `--agl-m` | Footprint model |
| Yaw | CSV · XMP `Camera:Yaw` / `drone-dji:GimbalYawDegree` · EXIF `GPSImgDirection` · filename · `--yaw-from-track` | 0 (image top = north), labelled; or skipped with `--require-yaw` |
| Pitch, roll | CSV · XMP `Camera:Pitch/Roll` / `drone-dji:GimbalPitchDegree` (+90) `/GimbalRollDegree` | `--default-*-deg` (0 = nadir), labelled |
| Focal length (px) | CSV `fx`/`fy` · CSV mm + sensor · XMP `drone-dji:CalibratedFocalLength` · EXIF `FocalLength` + `FocalPlane*Resolution` · `--focal-length-px` · `--focal-length-mm` + sensor · 35 mm equivalent (approximate) · `--hfov-deg` · `--fov-*-ft` + AGL | Footprint model |
| Principal point | CSV `cx`/`cy` · DJI calibrated optical centre | Image centre, labelled |
| Image size | CSV `width`/`height` · the image file | Image skipped |

**Angle convention used internally** (same as the ANAFI ray write-up and Pix4D): yaw = pitch = roll = 0 means looking straight down with the top of the image towards north; yaw 90 puts the image top towards east; pitch is measured from nadir. DJI gimbal pitch (−90 = nadir) is converted by adding 90. A pitch more than 45° from nadir is flagged in the report as a likely convention mistake.

## CSV format

One row per image; only the image column is required, and column names are case-insensitive.

| Field | Accepted column names |
|---|---|
| Image | `image`, `filename`, `image_name`, `image_path`, `file`, `name` |
| Latitude / longitude (decimal degrees) | `lat`, `latitude`, `gps_lat` / `lon`, `lng`, `longitude`, `gps_lon` |
| Height above ground (m) | `agl`, `agl_m`, `alt_agl`, `relative_altitude`, `above_ground_altitude`, `height_agl` (or `altitude` with `--csv-altitude-is-agl`) |
| Yaw (deg, clockwise from north) | `yaw`, `heading`, `camera_yaw`, `gimbal_yaw`, `gpsimgdirection` |
| Pitch / roll (deg) | `pitch`, `camera_pitch` (see `--csv-pitch-convention`); `gimbal_pitch` (always DJI style); `roll`, `camera_roll`, `gimbal_roll` |
| Intrinsics | `fx`/`focal_px`, `fy`, `cx`, `cy`; or `focal_length_mm` + `sensor_width_mm` [+ `sensor_height_mm`]; or `focal_length_35mm` |
| Image size (px) | `width`/`image_width`, `height`/`image_height` |
| Time | `timestamp`, `datetime`, `time` (ISO 8601 or `YYYY:MM:DD HH:MM:SS`) |

```csv
filename,latitude,longitude,relative_altitude,yaw,fx,width,height
DJI_0001.JPG,10.012345,105.678901,20.0,92.5,1280.4,1280,960
```

## Outputs

`<outdir>/output.gpkg`, all layers in **EPSG:4326**:

| Layer | Geometry | Columns |
|---|---|---|
| `detections` | Point | `source_img`, `score` (v1) + `class`, `method` |
| `spray_zones` | Polygon | `cell_id`, `detection_count`, `spray_decision` (v1) + `area_m2`, `grid_col`, `grid_row`, `grid_epsg`, `grid_cell_m` |
| `farm_boundary` | Polygon | `name` (v1) + `source` (`file` / `image_footprints` / `detections_convex_hull`), `area_m2` |
| `spray_area` | Polygon | Cells to spray, dissolved: one row per decision (`Yes`, or each band), `cell_count`, `area_m2` |
| `no_spray_area` | Polygon | Boundary minus the spray area (or the dissolved `No` cells when there is no boundary to clip to), `area_m2` |
| `image_footprints` | Polygon | Ground outline of each image, `source_img`, `method`, `area_m2` |

`<outdir>/geolocation_report.csv`: one row per image with the method used (`ray`, `footprint` or `skipped`), the number of detections, every geometry value, its source, and notes (missing fields, assumptions, EXIF orientation not 1, digital zoom).

## Geometry model

**Ray model** (used when position, AGL and focal length are known). For the pixel at the centre of each bounding box: back-project through the pinhole camera, rotate by R = Rz(yaw)·Ry(pitch)·Rx(roll) into north-east-down, convert to east-north-up, and intersect with the ground. With `--dem`, the ray is stepped against the terrain (bilinear heights, 0.25 m steps, then bisection to 1 mm), with heights taken relative to the ground below the camera. The east/north offset is turned into latitude/longitude with a WGS84 geodesic. Offsets over 1 km, and rays at or above the horizon, are dropped and counted. This follows the ANAFI ground-target write-up (Correia et al. 2022; ray–terrain idea after Rossi et al. 2025).

**Footprint model** (v1, used otherwise). The image covers `--fov-width-ft` × `--fov-height-ft` on the ground, rotated by yaw; pitch and roll are ignored.

Accuracy is still bounded by the inputs: GPS error (typically 1–3 m without RTK), the quality of AGL (above take-off is not above the ground under the camera on sloping fields), yaw, and focal length. Lens distortion is not modelled.

## Behaviour at the edges

| Situation | Behaviour |
|---|---|
| Duplicate basenames across subfolders | First match wins; duplicates listed on stderr |
| Image missing, unreadable, or without usable position | Its detections are skipped and listed on stderr with the reason |
| Missing AGL or focal length | Footprint model for that image; reason in the report |
| No yaw | 0 assumed and labelled (v1 behaviour); `--yaw-from-track` or `--require-yaw` to avoid it |
| Every annotation filtered out | Warns with the classes actually present |
| Nothing survives | Writes all layers empty, with correct schema and CRS |
| Existing `output.gpkg` | Replaced, so layers from an older run cannot linger |

## Container

```bash
apptainer build generate_geopackage.sif generate_geopackage.def
apptainer run --bind /fs/ess/PAS2699:/fs/ess/PAS2699 generate_geopackage.sif --json ... --outdir ... --imagedir ...
```

CPU only — do not pass `--nv`. Same dependencies as v1: `pyogrio`, `pyproj` and `shapely` wheels are enough; v2 adds no required dependency. `requirements.txt` is resolved against Python 3.13, hence the `python:3.13-slim-bookworm` base; change one and re-resolve the other. No system GDAL/PROJ/GEOS is installed on purpose — the wheels vendor their own, and a second copy is the classic route to two PROJ data directories and silently wrong reprojection. The build writes and re-reads a GeoPackage and checks the CRS, so a broken vendored library fails the build, not a job.

`rasterio` is needed **only** for `--dem`, and is not in the image (the Workflow Studio step doesn't offer a DEM). It ships its own GDAL/PROJ too, so if you add it, keep the build-time self-check passing to make sure the PROJ copies agree.

## Grid lattice

Spray-grid cells sit on a fixed lattice in the local UTM zone: cell edges are integer multiples of the cell size (`--grid-width`/`--grid-height` in metres), not the corner of the boundary. Two maps of the same area with the same cell size therefore share cells, identified by (`grid_col`, `grid_row`) with `grid_epsg` and `grid_cell_m` recorded per cell, which is what `compare_maps.py` joins on. This shifts cell edges relative to v1, which started the grid at the detections' south-west corner; counts per cell can differ from a v1 run, the detections themselves do not move.

## Tests

```bash
python tests/test_generate_geopackage.py   # 39 checks (13 on rates); the DEM case is skipped without rasterio
python tests/test_grid_alignment.py        # 9 checks: fixed-lattice grid, run-only extent, compare_maps layers
```

`tests/v1_generate_geopackage.py` is the v1 script, kept as the reference. The checks cover: a v1 command gives the same detections as v1, within 2 cm and exactly on the footprint model's intended point (v1's error is its flat-earth conversion), with the detections-hull boundary; with the default flags a DJI image (XMP gimbal yaw, height and lens) still lands where v1 put it; ray geometry at nadir, with DJI yaw 90°, and at 10° pitch; CSV-only and CSV-plus-image metadata; filename metadata with yaw from the track; spray + no-spray areas adding up to a boundary file; a sloping DEM; and the footprint fallback with labelled assumptions.

## Workflow Studio step

The platform runs this job as the **🌐 Geospatial (GeoPackage)** step (`backend/steps/geospatial/step.json`, settings page `frontend/app/pages/geospatialStep.tsx`).

- Every v2 option is a step setting, and each flag is passed **only when its setting differs from the default**. A node with default settings therefore sends exactly the v1 command line — saved templates render the same job as before, and still run on a v1 container.
- Optional inputs: `metadata_csv` (`csv_data`, staged as `/input/metadata.csv`) and `boundary` (`geopackage`, staged as `/input/boundary.gpkg`). A wired boundary is used unless `boundary_mode` is `footprints`.
- Extra output: `geolocation_report` (`geolocation_report.csv`).
- The step sets **spray levels only**. Rates per level are set in the **Flight Plan** step (`generate_flight_plan.py --level-rates`), so the step never passes `--spray-rates`, `--rate-mode`, `--label-rate` or `--rate-unit`; those flags are for running the script on its own.
- GeoPackages from this version carry a `spray_legend` table (level, starting value, cells, area). The Geospatial Map Viewer builds its legend from it, and falls back to the step settings for older GeoPackages.
- Changing any v2 setting needs the v2 container: rebuild the `.sif` from `generate_geopackage.def`, publish it, and point `generate-geopackage` in `backend/image_sources.json` (and the Tapis app's container image) at it. A v1 container fails such a run with `unrecognized arguments`.

## Pipeline position

```
images  →  zero_shot_annotation.py  →  annotations .json  ┐
                                                          ├→  generate_geopackage.py  →  output.gpkg
images (EXIF/XMP) and/or metadata CSV  ─────────────────── ┘                              + geolocation_report.csv
```
