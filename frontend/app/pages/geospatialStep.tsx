import { useState } from "react";
import type { ReactNode } from "react";
import {
  ActionIcon, Alert, Badge, Button, Checkbox, Collapse, Group, NumberInput, Paper, Select,
  SimpleGrid, Slider, Stack, Text, TextInput, ThemeIcon, UnstyledButton,
} from "@mantine/core";
import {
  IconAdjustments, IconBorderOuter, IconCamera, IconChevronDown, IconGridDots, IconInfoCircle,
  IconPlus, IconTarget, IconTrash,
} from "@tabler/icons-react";
import type { StepConfigField, StepPanelProps } from "./types";
import GenericConfigForm from "./GenericConfigForm";

// Settings page for the 'geospatial' step (jobs/generate_geopackage, v2).
//
// The step has ~35 CLI options; this page asks four plain-language questions
// instead (what to map, how to place it, what the field is, when to spray) and
// keeps the rest under "Advanced". It writes the same config keys step.json
// declares, so a saved template and the rendered job are unaffected by how the
// page looks. Optional numbers are removed from the config when cleared, which
// is what keeps their flags off the command line (step.json's "if" guards).
//
// The defaults are v1 behaviour (footprint model, detections-hull boundary),
// and the summary at the top says so, so turning on a v2 model is a visible
// choice rather than a side effect.
//
// Registered in registry.ts under the key "geospatial".

type Cfg = Record<string, any>;

// Keys this page has its own controls for. Any other config_schema key (one
// added to step.json later) is still editable, through the Advanced section.
const HANDLED = new Set([
  "class_filter", "score_threshold", "grid_width", "grid_height", "spray_mode", "spray_levels",
  "spray_thresholds", "spray_metric", "min_weed_percent", "patch_merge", "vote_threshold",
  "geolocation", "fov_width_ft", "fov_height_ft", "gps_offset_x_ft", "gps_offset_y_ft",
  "yaw_from_track", "require_yaw", "yaw_offset_deg", "agl_m", "focal_length_mm", "sensor_width_mm",
  "sensor_height_mm", "focal_length_px", "hfov_deg", "default_pitch_deg", "default_roll_deg",
  "boundary_mode", "boundary_hull", "no_clip_grid", "footprint_scope", "metadata_priority",
  "csv_pitch_convention", "csv_altitude_is_agl", "filename_regex", "filename_timestamp_format",
]);

export default function GeospatialStepPanel(props: StepPanelProps) {
  const { config, onChange, step, connectedInputs } = props;
  const schema = step.config_schema || {};
  const [advancedOpen, setAdvancedOpen] = useState(false);
  const [lensOpen, setLensOpen] = useState(false);

  // What the engine will use: the node's value, else the step.json default.
  const v = (key: string) => (config[key] !== undefined ? config[key] : schema[key]?.default);
  const set = (patch: Cfg) => {
    const next = { ...config, ...patch };
    // A cleared optional field is dropped rather than stored as "", so its
    // "if"-guarded flag stays off the command line.
    for (const [k, val] of Object.entries(patch)) {
      if (val === "" || val === null || val === undefined) delete next[k];
    }
    onChange(next);
  };

  const csvWired = !!connectedInputs.metadata_csv;
  const boundaryWired = !!connectedInputs.boundary;

  const geolocation = String(v("geolocation") ?? "footprint");
  const usesCamera = geolocation !== "footprint";
  const boundaryMode = String(v("boundary_mode") ?? "detections");
  // The script uses a wired boundary in "detections" and "auto" mode.
  const boundaryChoice = boundaryMode === "footprints" || (!boundaryWired && boundaryMode === "auto")
    ? "images"
    : boundaryWired ? "file" : "detections";
  const sprayByArea = v("spray_metric") === "area";
  const banded = v("spray_mode") === "custom";
  const headingChoice = v("require_yaw")
    ? (v("yaw_from_track") ? "track_or_skip" : "skip")
    : (v("yaw_from_track") ? "track" : "north");
  const v1Mode = geolocation === "footprint" && boundaryChoice === "detections" && !sprayByArea;

  const levels = splitList(v("spray_levels"));
  const thresholds = splitList(v("spray_thresholds"));
  const bands = levels.length ? levels.map((name, i) => ({ name, threshold: thresholds[i] ?? "" })) : [];
  const setBands = (next: Band[]) =>
    set({
      // Level names are space-separated on the command line, so no spaces inside one.
      spray_levels: next.map((b) => b.name.replace(/\s+/g, "_")).join(" "),
      spray_thresholds: next.map((b) => b.threshold).join(" "),
    });
  const problems = sprayProblems({ banded, bands });

  const extraKeys = Object.keys(schema).filter((k) => !HANDLED.has(k));

  return (
    <Stack gap="md">
      <Summary v={v} v1Mode={v1Mode} boundaryChoice={boundaryChoice} />

      {/* 1. What to map ------------------------------------------------- */}
      <Section icon={<IconTarget size={16} />} title="What to map" color="red">
        <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="md">
          <TextInput
            label="Object class"
            description="The label to keep from the detections. Type 'all' to keep every class."
            placeholder="weed"
            value={String(config.class_filter ?? "")}
            onChange={(e) => set({ class_filter: e.currentTarget.value })}
          />
          <div>
            <Text size="sm" fw={500}>Minimum confidence: {Number(v("score_threshold")).toFixed(2)}</Text>
            <Text size="xs" c="dimmed" mb={8}>Detections scoring lower are ignored.</Text>
            <Slider
              min={0} max={1} step={0.05}
              value={Number(v("score_threshold"))}
              onChange={(val) => set({ score_threshold: val })}
              marks={[{ value: 0.25, label: "0.25" }, { value: 0.5, label: "0.5" }, { value: 0.75, label: "0.75" }]}
              mb="md"
            />
          </div>
        </SimpleGrid>
      </Section>

      {/* 2. Placing detections on the ground ---------------------------- */}
      <Section icon={<IconCamera size={16} />} title="How should detections be placed on the map?" color="blue">
        <ChoiceCards
          value={geolocation}
          onChange={(val) => set({ geolocation: val })}
          options={[
            {
              value: "footprint", title: "Fixed footprint", badge: "Same as before",
              text: "Every photo covers the same ground area, rotated by the drone's heading. Simple and predictable.",
            },
            {
              value: "auto", title: "Use camera data", badge: "Recommended",
              text: "Uses each photo's height, lens and camera angle (DJI, Parrot, or a CSV). Photos without that data fall back to the fixed footprint.",
            },
            {
              value: "ray", title: "Camera data only",
              text: "Like 'Use camera data', but photos missing height or lens data are left out instead.",
            },
          ]}
        />

        {geolocation !== "ray" && (
          <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="md" mt="md">
            <NumberInput
              label="Ground covered by one photo — width"
              description={usesCamera ? "Used for photos without camera data." : "Measure once for your drone and flight height."}
              suffix=" ft" min={0} decimalScale={2}
              value={v("fov_width_ft")}
              onChange={(val) => set({ fov_width_ft: val })}
            />
            <NumberInput
              label="Ground covered by one photo — height"
              description="Along the drone's direction of travel."
              suffix=" ft" min={0} decimalScale={2}
              value={v("fov_height_ft")}
              onChange={(val) => set({ fov_height_ft: val })}
            />
          </SimpleGrid>
        )}

        <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="md" mt="md">
          <Select
            label="If a photo has no heading"
            description="Heading = which way the top of the photo points."
            data={[
              { value: "north", label: "Assume it points north" },
              { value: "track", label: "Estimate from the flight path" },
              { value: "track_or_skip", label: "Estimate from the flight path, else skip it" },
              { value: "skip", label: "Skip the photo" },
            ]}
            value={headingChoice}
            allowDeselect={false}
            onChange={(val) => set({
              yaw_from_track: val === "track" || val === "track_or_skip",
              require_yaw: val === "skip" || val === "track_or_skip",
            })}
          />
          <NumberInput
            label="Camera turned from drone's nose"
            description="Left/right turn of the camera mount, not tilt. Leave 0 if the top of the photo faces forward."
            suffix="°" min={-180} max={180}
            value={v("yaw_offset_deg")}
            onChange={(val) => set({ yaw_offset_deg: val })}
          />
        </SimpleGrid>

        {usesCamera && (
          <Paper withBorder radius="md" p="sm" mt="md">
            <UnstyledButton onClick={() => setLensOpen((o) => !o)} style={{ width: "100%" }}>
              <Group justify="space-between" wrap="nowrap">
                <div>
                  <Text size="sm" fw={500}>Missing camera data? Fill it in here</Text>
                  <Text size="xs" c="dimmed">
                    Used only for photos that don't record it.
                    {csvWired && " The wired metadata CSV is checked first."}
                  </Text>
                </div>
                <IconChevronDown size={16} style={{ transform: lensOpen ? "rotate(180deg)" : undefined, transition: "transform 150ms" }} />
              </Group>
            </UnstyledButton>
            <Collapse expanded={lensOpen}>
              <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="md" mt="sm">
                <NumberInput label="Flight height above ground" suffix=" m" min={0} value={v("agl_m") ?? ""}
                  onChange={(val) => set({ agl_m: val })} />
                <NumberInput label="Horizontal field of view" description="Or give the lens below." suffix="°" min={0} max={180}
                  value={v("hfov_deg") ?? ""} onChange={(val) => set({ hfov_deg: val })} />
                <NumberInput label="Lens focal length" suffix=" mm" min={0} decimalScale={2}
                  value={v("focal_length_mm") ?? ""} onChange={(val) => set({ focal_length_mm: val })} />
                <NumberInput label="Sensor width" description="Needed with the focal length." suffix=" mm" min={0} decimalScale={2}
                  value={v("sensor_width_mm") ?? ""} onChange={(val) => set({ sensor_width_mm: val })} />
                <NumberInput label="Camera tilt from straight down" description="0 = pointing straight down." suffix="°" min={-90} max={90}
                  value={v("default_pitch_deg")} onChange={(val) => set({ default_pitch_deg: val })} />
                <NumberInput label="Camera roll" suffix="°" min={-90} max={90}
                  value={v("default_roll_deg")} onChange={(val) => set({ default_roll_deg: val })} />
              </SimpleGrid>
            </Collapse>
          </Paper>
        )}
      </Section>

      {/* 3. Field boundary --------------------------------------------- */}
      <Section icon={<IconBorderOuter size={16} />} title="What is the field?" color="teal">
        <ChoiceCards
          value={boundaryChoice}
          onChange={(val) => set({ boundary_mode: val === "images" ? "footprints" : "detections" })}
          options={[
            boundaryWired
              ? {
                  value: "file", title: "The connected boundary", badge: "Wired",
                  text: "Uses the field outline from the 'boundary' input. The grid is cut to it and the no-spray area is calculated.",
                }
              : {
                  value: "detections", title: "Around the detections", badge: "Same as before",
                  text: "The tightest outline around everything detected. The grid only covers that area.",
                },
            {
              value: "images", title: "The area the photos cover",
              text: "The outline of all the photos together. The grid is cut to it and the no-spray area is calculated.",
            },
          ]}
        />
        {!boundaryWired && (
          <Text size="xs" c="dimmed" mt={6}>
            Have a field outline? Connect a GeoPackage to this step's <b>boundary</b> input.
          </Text>
        )}
        {boundaryChoice !== "detections" && (
          <Group mt="md" gap="xl">
            {boundaryChoice === "images" && (
              <Checkbox label="Fill gaps between flight lines" checked={!!v("boundary_hull")}
                onChange={(e) => set({ boundary_hull: e.currentTarget.checked })} />
            )}
            <Checkbox label="Don't cut the grid to the field" checked={!!v("no_clip_grid")}
              onChange={(e) => set({ no_clip_grid: e.currentTarget.checked })} />
          </Group>
        )}
      </Section>

      {/* 4. Spraying --------------------------------------------------- */}
      <Section icon={<IconGridDots size={16} />} title="When should a grid cell be sprayed?" color="orange">
        <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="md">
          <NumberInput label="Cell width" suffix=" ft" min={1} value={v("grid_width")}
            onChange={(val) => set({ grid_width: val })} />
          <NumberInput label="Cell height" suffix=" ft" min={1} value={v("grid_height")}
            onChange={(val) => set({ grid_height: val })} />
        </SimpleGrid>

        <ChoiceCards
          mt="md"
          value={sprayByArea ? "area" : "count"}
          onChange={(val) => set({ spray_metric: val })}
          options={[
            { value: "count", title: "Count detections", badge: "Same as before", text: "Decide by how many objects were found in the cell." },
            {
              value: "area", title: "Measure weed area",
              text: "Decide by how much of the cell is covered. Needs outlines (segmentation) in the results, and avoids counting the same weed twice in overlapping photos.",
            },
          ]}
        />

        <ChoiceCards
          mt="md"
          value={banded ? "custom" : "binary"}
          onChange={(val) => {
            if (val === "custom" && bands.length === 0) {
              onChange({
                ...config, spray_mode: "custom",
                spray_levels: "Low Medium High",
                spray_thresholds: sprayByArea ? "1 10 30" : "1 5 15",
              });
            } else {
              set({ spray_mode: val });
            }
          }}
          options={[
            { value: "binary", title: "Spray or don't", text: sprayByArea ? "Spray when the weed share reaches the minimum below." : "Spray any cell with at least one detection." },
            { value: "custom", title: "Spray levels", text: "Name levels (e.g. Low / Medium / High) and when each one starts. The Flight Plan step sets the rate for each." },
          ]}
        />

        {!banded && sprayByArea && (
          <NumberInput
            mt="md" maw={280}
            label="Spray when weed covers at least"
            suffix=" %" min={0} max={100} decimalScale={2}
            value={v("min_weed_percent")}
            onChange={(val) => set({ min_weed_percent: val })}
          />
        )}

        {banded && (
          <Stack gap={6} mt="md">
            <Group gap="xs" wrap="nowrap">
              <Text size="xs" c="dimmed" w={180}>Level name</Text>
              <Text size="xs" c="dimmed">Starts at {sprayByArea ? "(% weed)" : "(detections in the cell)"}</Text>
            </Group>
            {bands.map((b, i) => (
              <Group key={i} gap="xs" wrap="nowrap">
                <TextInput w={180} value={b.name}
                  onChange={(e) => setBands(bands.map((x, j) => (j === i ? { ...x, name: e.currentTarget.value } : x)))} />
                <NumberInput w={140} min={0} suffix={sprayByArea ? " %" : ""} value={b.threshold}
                  onChange={(val) => setBands(bands.map((x, j) => (j === i ? { ...x, threshold: String(val) } : x)))} />
                <ActionIcon variant="subtle" color="gray" aria-label="Remove level" disabled={bands.length <= 1}
                  onClick={() => setBands(bands.filter((_, j) => j !== i))}>
                  <IconTrash size={16} />
                </ActionIcon>
              </Group>
            ))}
            <Group>
              <Button size="xs" variant="light" leftSection={<IconPlus size={14} />}
                onClick={() => setBands([...bands, { name: `Level${bands.length + 1}`, threshold: "" }])}>
                Add level
              </Button>
            </Group>
            {bands.some((b) => b.threshold === "" || !b.name.trim()) && (
              <Text size="xs" c="red">Every level needs a name and a starting value, or the run will fail.</Text>
            )}
            <Text size="xs" c="dimmed">
              List levels from lowest to highest. A cell gets the highest level it reaches; below the first, it isn't sprayed.
            </Text>
            <Text size="xs" c="dimmed">
              How much to spray at each level is set in the Flight Plan step, which lists these levels by name.
            </Text>
          </Stack>
        )}

        {sprayByArea && (
          <Text size="xs" c="orange" mt="sm">
            Weed area needs outlines (segmentation polygons) in the results. With boxes only the job stops — use “Count detections”.
          </Text>
        )}
        {problems.map((p) => (
          <Text key={p} size="xs" c="red" mt={4}>{p}</Text>
        ))}
      </Section>

      {/* Advanced -------------------------------------------------------- */}
      <Paper withBorder radius="md" p="sm">
        <UnstyledButton onClick={() => setAdvancedOpen((o) => !o)} style={{ width: "100%" }}>
          <Group justify="space-between" wrap="nowrap">
            <Group gap="sm" wrap="nowrap">
              <ThemeIcon variant="light" color="gray" radius="xl"><IconAdjustments size={16} /></ThemeIcon>
              <div>
                <Text size="sm" fw={500}>Advanced</Text>
                <Text size="xs" c="dimmed">GPS offset, metadata sources, filenames, patch merging — most flights don't need these.</Text>
              </div>
            </Group>
            <IconChevronDown size={16} style={{ transform: advancedOpen ? "rotate(180deg)" : undefined, transition: "transform 150ms" }} />
          </Group>
        </UnstyledButton>
        <Collapse expanded={advancedOpen}>
          <Stack gap="md" mt="md">
            <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="md">
              <NumberInput label="GPS offset — sideways" description="Antenna to camera, towards the right of the photo."
                suffix=" ft" decimalScale={2} value={v("gps_offset_x_ft")} onChange={(val) => set({ gps_offset_x_ft: val })} />
              <NumberInput label="GPS offset — forwards" description="Antenna to camera, towards the top of the photo."
                suffix=" ft" decimalScale={2} value={v("gps_offset_y_ft")} onChange={(val) => set({ gps_offset_y_ft: val })} />
            </SimpleGrid>

            {usesCamera && (
              <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="md">
                <NumberInput label="Focal length in pixels" description="Instead of lens + sensor size."
                  suffix=" px" min={0} value={v("focal_length_px") ?? ""} onChange={(val) => set({ focal_length_px: val })} />
                <NumberInput label="Sensor height" description="Worked out from the photo shape if blank."
                  suffix=" mm" min={0} decimalScale={2} value={v("sensor_height_mm") ?? ""} onChange={(val) => set({ sensor_height_mm: val })} />
              </SimpleGrid>
            )}

            <TextInput
              label="Metadata source order"
              description={`Which source wins when several have a value. Blank: ${usesCamera ? "csv,xmp,exif,filename" : "csv,exif,filename (as before)"}.`}
              placeholder={usesCamera ? "csv,xmp,exif,filename" : "csv,exif,filename"}
              value={String(config.metadata_priority ?? "")}
              onChange={(e) => set({ metadata_priority: e.currentTarget.value.replace(/\s+/g, "") })}
            />

            {csvWired && (
              <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="md">
                <Select
                  label="CSV 'pitch' column means"
                  data={[
                    { value: "nadir-zero", label: "0 = straight down" },
                    { value: "horizon-zero", label: "0 = horizon (DJI style, −90 = down)" },
                  ]}
                  value={String(v("csv_pitch_convention"))}
                  allowDeselect={false}
                  onChange={(val) => set({ csv_pitch_convention: val })}
                />
                <Checkbox mt={28} label="CSV 'altitude' column is height above ground"
                  checked={!!v("csv_altitude_is_agl")} onChange={(e) => set({ csv_altitude_is_agl: e.currentTarget.checked })} />
              </SimpleGrid>
            )}

            <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="md">
              <TextInput
                label="Read metadata from filenames"
                description="A regex with named groups lat, lon, agl, yaw, timestamp."
                placeholder="_(?P<lat>-?\d+\.\d+)_(?P<lon>-?\d+\.\d+)_"
                value={String(config.filename_regex ?? "")}
                onChange={(e) => set({ filename_regex: e.currentTarget.value })}
              />
              <TextInput
                label="Filename timestamp format"
                description="For the timestamp group, e.g. %Y%m%d_%H%M%S."
                disabled={!config.filename_regex}
                value={String(config.filename_timestamp_format ?? "")}
                onChange={(e) => set({ filename_timestamp_format: e.currentTarget.value })}
              />
            </SimpleGrid>

            <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="md">
              <Select
                label="Merging outlines from overlapping photos"
                description="Only matters when the results have outlines."
                data={[
                  { value: "vote", label: "Keep what most photos agree on" },
                  { value: "union", label: "Keep anything any photo found" },
                ]}
                value={String(v("patch_merge"))}
                allowDeselect={false}
                onChange={(val) => set({ patch_merge: val })}
              />
              {v("patch_merge") !== "union" && (
                <NumberInput label="Share of photos that must agree" description="Blank = 0.5 (half)."
                  min={0} max={1} step={0.05} decimalScale={2}
                  value={v("vote_threshold") ?? ""} onChange={(val) => set({ vote_threshold: val })} />
              )}
            </SimpleGrid>

            <Select
              label="Draw photo outlines for"
              maw={360}
              data={[
                { value: "all", label: "Every photo" },
                { value: "annotated", label: "Only photos with detections" },
              ]}
              value={String(v("footprint_scope"))}
              allowDeselect={false}
              onChange={(val) => set({ footprint_scope: val })}
            />

            {extraKeys.length > 0 && (
              <GenericConfigForm
                {...props}
                step={{
                  ...step,
                  config_schema: Object.fromEntries(extraKeys.map((k) => [k, schema[k]])) as Record<string, StepConfigField>,
                }}
              />
            )}
          </Stack>
        </Collapse>
      </Paper>
    </Stack>
  );
}

// Big-modal panel: the cards need the width.
(GeospatialStepPanel as any).modalSize = "xl";

// --- pieces -------------------------------------------------------------

function Section({ icon, title, color, children }: { icon: ReactNode; title: string; color: string; children: ReactNode }) {
  return (
    <Paper withBorder radius="md" p="md">
      <Group gap="sm" mb="sm" wrap="nowrap">
        <ThemeIcon variant="light" color={color} radius="xl">{icon}</ThemeIcon>
        <Text fw={600} size="sm">{title}</Text>
      </Group>
      {children}
    </Paper>
  );
}

interface Choice {
  value: string;
  title: string;
  text: string;
  badge?: string;
}

function ChoiceCards({ value, onChange, options, mt }: {
  value: string; onChange: (v: string) => void; options: Choice[]; mt?: string;
}) {
  return (
    <SimpleGrid cols={{ base: 1, sm: options.length }} spacing="sm" mt={mt}>
      {options.map((o) => {
        const selected = o.value === value;
        return (
          <UnstyledButton
            key={o.value}
            onClick={() => onChange(o.value)}
            aria-pressed={selected}
            style={{
              padding: 12,
              borderRadius: 8,
              border: `${selected ? 2 : 1}px solid ${selected ? "var(--mantine-color-blue-filled)" : "var(--mantine-color-default-border)"}`,
              background: selected ? "var(--mantine-color-blue-light)" : undefined,
              margin: selected ? 0 : 1,
            }}
          >
            <Group justify="space-between" gap={6} wrap="nowrap" align="flex-start">
              <Text size="sm" fw={600}>{o.title}</Text>
              {o.badge && <Badge size="xs" variant={selected ? "filled" : "light"}>{o.badge}</Badge>}
            </Group>
            <Text size="xs" c="dimmed" mt={4}>{o.text}</Text>
          </UnstyledButton>
        );
      })}
    </SimpleGrid>
  );
}

// One sentence saying what the step will do with the current settings.
function Summary({ v, v1Mode, boundaryChoice }: { v: (k: string) => any; v1Mode: boolean; boundaryChoice: string }) {
  const cls = String(v("class_filter") || "weed");
  const what = cls.toLowerCase() === "all" ? "All detections" : `'${cls}' detections`;
  const place = {
    footprint: `placed with a fixed ${v("fov_width_ft")}×${v("fov_height_ft")} ft photo footprint`,
    auto: "placed from each photo's camera data (fixed footprint where it's missing)",
    ray: "placed from each photo's camera data (photos without it are skipped)",
  }[String(v("geolocation"))] ?? "";
  const field = {
    detections: "the field is the outline around them",
    images: "the field is the area the photos cover",
    file: "the field is the connected boundary",
  }[boundaryChoice];
  const byArea = v("spray_metric") === "area";
  const spray = v("spray_mode") === "custom"
    ? `cells get a spray level by ${byArea ? "weed area" : "detection count"}`
    : byArea ? `cells with ≥ ${v("min_weed_percent")}% weed are sprayed` : "cells with any detection are sprayed";

  return (
    <Alert
      variant="light"
      color={v1Mode ? "gray" : "blue"}
      icon={<IconInfoCircle size={18} />}
      title={v1Mode ? "Same behaviour as earlier runs" : "Using new mapping options"}
    >
      <Text size="sm">
        {what} with confidence ≥ {Number(v("score_threshold")).toFixed(2)} are {place}; {field}; on a{" "}
        {v("grid_width")}×{v("grid_height")} ft grid, {spray}.
      </Text>
      {!v1Mode && (
        <Text size="xs" c="dimmed" mt={4}>
          Results will differ from runs made with the old settings. geolocation_report.csv lists, for every photo, which data was used.
        </Text>
      )}
    </Alert>
  );
}

interface Band {
  name: string;
  threshold: string;
}

// The combinations the script refuses (generate_geopackage.py parse_args), shown
// while editing. The same rules run again before launch (backend/engine/config_checks.py).
function sprayProblems({ banded, bands }: { banded: boolean; bands: Band[] }): string[] {
  const out: string[] = [];
  const th = bands.map((b) => Number(b.threshold));
  if (banded && bands.length > 1 && th.every(Number.isFinite) && th.some((t, i) => i > 0 && t <= th[i - 1])) {
    out.push("Starting values should increase from the first level to the last.");
  }
  return out;
}

function splitList(value: unknown): string[] {
  return String(value ?? "").split(/\s+/).filter(Boolean);
}
