# Camera Estimation (`estimate-camera`)

Measures, from the images themselves, the two camera values some datasets don't provide (WeedyRice-RGBMS-DB, for example): the **focal length** in pixels and each image's **yaw** (which way the top of the image points).

Consecutive frames of a flight line overlap. Matching features between frame *i* and *i+1* gives the ground's shift in pixels; the GPS positions give the distance flown and the course. For a straight-down camera over flat ground:

```
GSD = distance_m / shift_px      fx = AGL / GSD
b   = atan2(-dx, dy)             yaw = course - b
```

`fx` is the median over all pairs. `yaw` is per image, averaged along its flight line.

## Usage

```bash
python estimate_camera_from_overlap.py --metadata geo.csv --images images --out geo_cam.csv
```

| Input | |
|---|---|
| `--metadata` | CSV with `filename`, `latitude`, `longitude`, `agl` (height above ground, m), optional `timestamp` |
| `--images` | image folder, searched recursively |

| Option | Default | |
|---|---|---|
| `--fx` | estimated | known focal length (px, at the images' size) |
| `--window` | 4 | pairs either side averaged for each image's yaw |
| `--line-turn-deg` | 20 | course change that starts a new flight line |
| `--min-inliers` | 40 | matched features for a pair to count |
| `--max-width` | 1280 | downscale for matching |

Output: `geo_cam.csv` (the input columns plus `fx`, `fy`, `yaw`) and `geo_cam_pairs.csv` (every pair's measurement, for checking).

## In the Workflow Studio

Step **📷 Camera Estimation** (`backend/steps/camera_estimation/step.json`): wire a CSV Dataset to `metadata` and the images to `images`. Then wire `camera_csv` to the GeoPackage step's `metadata_csv` input and set that step's **geolocation** to `auto` or `ray`, because the default footprint model doesn't use `fx`. It runs on one CPU core, in about 32 s for 247 images.

The Tapis app `estimate-camera` (version 1.0.0) has to be registered once, running the container built from `estimate_camera.def`:

```bash
apptainer build estimate-camera.sif estimate_camera.def
```

## Checks

`python tests/test_gps_pipeline.py` (needs OpenCV, geopandas) renders a synthetic flight: nadir camera, 20 m AGL, focal length 1000 px, two passes in opposite directions, 15 cm GPS noise. It then runs this script and `../generate_geopackage/generate_geopackage.py`. Expected: focal length within 2 %, yaw within 3°, mapped patches IoU ≥ 0.85 with the truth.

## Limits

- Lens distortion isn't modelled and flat ground is assumed.
- Assumes a straight-down camera, steady height along each line, and overlapping consecutive frames. It suits mapping flights, not oblique or hovering imagery.
