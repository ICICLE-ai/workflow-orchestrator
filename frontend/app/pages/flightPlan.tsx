import { useEffect, useMemo, useRef, useState } from "react";
import type { ComponentType } from "react";
import {
  Stack, Group, Text, Title, NumberInput, ScrollArea, Badge, Select, Button, Alert,
  TextInput, SegmentedControl, Table, ActionIcon, Loader,
} from "@mantine/core";
import { IconSearch, IconCurrentLocation, IconFocus2, IconX } from "@tabler/icons-react";
import type { StepPanelProps } from "./types";
import { apiFetch } from "../lib/api";
import ParamSection from "../components/ParamSection";

// Type-only imports — see geospatialMap.tsx for why Leaflet is loaded lazily,
// client-side only.
import type { MapContainerProps, TileLayerProps, GeoJSONProps, MarkerProps } from "react-leaflet";
import type * as LeafletNS from "leaflet";
import markerIcon2x from "leaflet/dist/images/marker-icon-2x.png?url";
import markerIcon from "leaflet/dist/images/marker-icon.png?url";
import markerShadow from "leaflet/dist/images/marker-shadow.png?url";
import "leaflet/dist/leaflet.css";

// Settings panel for the 'flight_plan' step (backend/steps/flight_plan/step.json)
// — turns a farm GeoPackage into an autonomous spray-drone flight plan
// (waypoints + timing), respecting nozzle swath, tank capacity, dispersion
// rate, and battery limits.
//
// Each parameter group below pairs a plain-language explainer with a small
// live diagram that reacts to the current values — not a computed flight
// plan (that's what the actual Tapis app produces), just an illustrative,
// proportionally-scaled visual so the numbers mean something before you run
// the job. Home position is the one field that's genuinely interactive:
// click (or drag the marker) on the map instead of typing raw coordinates.
//
// Registered in registry.ts under the key "flight_plan".
export default function FlightPlanPanel({ config, onChange, step, connectedInputs, runId }: StepPanelProps) {
  const val = (key: string) => {
    const v = config[key];
    return v !== undefined ? Number(v) : Number(step.config_schema[key]?.default ?? 0);
  };
  const set = (key: string, value: number | string) => onChange({ ...config, [key]: value });
  // Optional numbers: cleared -> removed, so their "if"-guarded flags stay off the command line.
  const setOptional = (key: string, value: number | string) => {
    const next = { ...config, [key]: value };
    if (value === "" || value === null || value === undefined) delete next[key];
    onChange(next);
  };
  const optional = (key: string) => (config[key] === undefined || config[key] === "" ? "" : Number(config[key]));

  const nozzleSwathFt = val("nozzle_swath_ft");
  const flightHeightFt = val("flight_height_ft");
  const tankCapacityGal = val("tank_capacity_gal");
  const nozzleFlowRateGpm = val("nozzle_flow_rate_gpm");
  const dispersionRateGpa = val("dispersion_rate_gpa");
  const batteryTimeMin = val("battery_time_min");
  const batteryReservePct = val("battery_reserve_pct");
  // Unset (or 0, 0) = the job starts from the field centre.
  const homeLat = val("home_lat");
  const homeLon = val("home_lon");
  const homeSet = Number.isFinite(homeLat) && Number.isFinite(homeLon) && (homeLat !== 0 || homeLon !== 0);
  const rateControl = String(config.rate_control ?? step.config_schema.rate_control?.default ?? "speed");

  const gpkgInputPort = step.inputs.find((p) => p.data_type === "geopackage")?.port_name;
  const isWired = !!(gpkgInputPort && connectedInputs[gpkgInputPort]);

  // Spray levels come from the GeoPackage step wired in; the rate per level is set here.
  const upstream = gpkgInputPort ? connectedInputs[gpkgInputPort] : undefined;
  const levels = upstream?.sourceType === "geospatial" ? upstreamLevels(upstream.config) : null;
  const rateUnit = String(config.rate_unit ?? step.config_schema.rate_unit?.default ?? "gal/acre");
  const levelRates = parseLevelRates(config.level_rates);
  const setLevelRates = (next: [string, string][]) => {
    const text = next.filter(([, r]) => r !== "").map(([n, r]) => `${n}=${r}`).join(" ");
    const out: Record<string, any> = { ...config, level_rates: text };
    if (!text) delete out.level_rates;
    onChange(out);
  };
  const setLevelRate = (name: string, rate: string) => {
    const next = levelRates.filter(([n]) => n !== name);
    const order = levels ? levels.map((l) => l.name) : [];
    next.push([name, rate]);
    next.sort((a, b) => rank(order, a[0]) - rank(order, b[0]));
    setLevelRates(next);
  };
  const strayRates = levels ? levelRates.filter(([n]) => !levels.some((l) => l.name === n)) : [];

  return (
    <ScrollArea style={{ height: "100%" }}>
      <Stack gap="lg" p="lg" maw={980} mx="auto">
        <div>
          <Title order={3}>🚁 Flight Plan Generator</Title>
          <Text size="sm" c="dimmed" mt={4}>
            Turns the wired GeoPackage into an autonomous spray-drone flight plan. The diagrams below are
            illustrative — proportioned from your current values, not the actual computed flight path.
          </Text>
        </div>

        <ParamSection
          title="Spray geometry"
          explainer="Nozzle swath is how wide a strip of ground each pass covers — wider means fewer passes but less precise coverage. Flight height is altitude above the crop canopy; higher flights widen the effective swath but increase drift risk."
          diagram={<SwathDiagram swathFt={nozzleSwathFt} heightFt={flightHeightFt} />}
        >
          <Group grow>
            <NumberInput label="Nozzle swath (ft)" min={1} decimalScale={1} value={nozzleSwathFt}
              onChange={(v) => set("nozzle_swath_ft", Number(v) || 0)} />
            <NumberInput label="Flight height (ft)" min={1} decimalScale={1} value={flightHeightFt}
              onChange={(v) => set("flight_height_ft", Number(v) || 0)} />
          </Group>
        </ParamSection>

        <ParamSection
          title="Tank & application rate"
          explainer="Tank capacity sets how much area the drone covers before returning to refill. Nozzle flow rate and dispersion rate together determine how fast the drone can fly while still applying the target amount of product per acre."
          diagram={<TankFlowDiagram tankGal={tankCapacityGal} flowGpm={nozzleFlowRateGpm} />}
        >
          <Group grow>
            <NumberInput label="Tank capacity (gal)" min={0.1} decimalScale={2} value={tankCapacityGal}
              onChange={(v) => set("tank_capacity_gal", Number(v) || 0)} />
            <NumberInput label="Nozzle flow rate (gpm)" min={0.001} decimalScale={3} value={nozzleFlowRateGpm}
              onChange={(v) => set("nozzle_flow_rate_gpm", Number(v) || 0)} />
            <NumberInput label="Dispersion rate (gal/acre)" min={0.01} decimalScale={2} value={dispersionRateGpa}
              onChange={(v) => set("dispersion_rate_gpa", Number(v) || 0)} />
          </Group>
        </ParamSection>

        <ParamSection
          title="Rate per spray level"
          explainer="The GeoPackage step gives every grid cell a spray level; set how much to spray at each one. A level left blank uses the dispersion rate above; 0 means the level isn't flown. The plan reports the total spray volume and the tank refills it needs. Leave every level blank to spray the whole plan at the dispersion rate, as before."
          diagram={null}
        >
          <Stack gap="sm">
            {levels ? (
              <Table withTableBorder withColumnBorders={false} verticalSpacing={4} maw={560}>
                <Table.Thead>
                  <Table.Tr>
                    <Table.Th>Level</Table.Th>
                    <Table.Th>Cells that reach</Table.Th>
                    <Table.Th>Rate ({rateUnit})</Table.Th>
                  </Table.Tr>
                </Table.Thead>
                <Table.Tbody>
                  {levels.map((l) => (
                    <Table.Tr key={l.name}>
                      <Table.Td><Text size="sm" fw={500}>{l.name}</Text></Table.Td>
                      <Table.Td><Text size="xs" c="dimmed">{l.from}</Text></Table.Td>
                      <Table.Td>
                        <NumberInput size="xs" w={140} min={0} decimalScale={4}
                          placeholder={rateUnit === "gal/acre" ? `${dispersionRateGpa} (dispersion)` : "dispersion rate"}
                          value={levelRates.find(([n]) => n === l.name)?.[1] ?? ""}
                          onChange={(v) => setLevelRate(l.name, v === "" ? "" : String(v))} />
                      </Table.Td>
                    </Table.Tr>
                  ))}
                </Table.Tbody>
              </Table>
            ) : (
              <TextInput
                label="Rate per level"
                description={isWired
                  ? "The levels aren't known here (the GeoPackage doesn't come straight from a GeoPackage step). Type LEVEL=RATE pairs using its level names."
                  : "Wire a GeoPackage step in to list its levels here, or type LEVEL=RATE pairs."}
                placeholder="Low=1 Medium=3 High=5"
                value={String(config.level_rates ?? "")}
                onChange={(e) => {
                  const out: Record<string, any> = { ...config, level_rates: e.currentTarget.value };
                  if (!e.currentTarget.value.trim()) delete out.level_rates;
                  onChange(out);
                }}
                maw={560}
              />
            )}
            {strayRates.length > 0 && (
              <Alert color="orange" variant="light" p="xs" maw={560}>
                <Group gap="xs">
                  <Text size="xs">
                    Rates for levels the GeoPackage step doesn't have: {strayRates.map(([n, r]) => `${n}=${r}`).join(", ")}.
                  </Text>
                  <Button size="compact-xs" variant="subtle" color="orange"
                    onClick={() => setLevelRates(levelRates.filter(([n]) => !strayRates.some(([x]) => x === n)))}>
                    Remove them
                  </Button>
                </Group>
              </Alert>
            )}
            {levelProblems(String(config.level_rates ?? "")).map((p) => (
              <Text key={p} size="xs" c="red">{p}</Text>
            ))}
            <Group grow align="flex-start">
              <Select
                label="Rate unit"
                data={["gal/acre", "L/ha"]}
                value={rateUnit}
                allowDeselect={false}
                onChange={(v) => set("rate_unit", v || "gal/acre")}
                comboboxProps={{ withinPortal: true, zIndex: 10002 }}
              />
              <Select
                label="Deliver each level's rate by"
                data={[
                  { value: "speed", label: "Ground speed (fixed nozzle flow)" },
                  { value: "flow", label: "Flow rate (one ground speed)" },
                ]}
                value={rateControl}
                allowDeselect={false}
                onChange={(v) => set("rate_control", v || "speed")}
                comboboxProps={{ withinPortal: true, zIndex: 10002 }}
              />
            </Group>
            <Group grow align="flex-start">
              <NumberInput label="Minimum rate (gal/acre)" description="Optional: warn below this."
                min={0} decimalScale={3} value={optional("min_rate_gpa")}
                onChange={(v) => setOptional("min_rate_gpa", v)} />
              {rateControl === "flow" ? (
                <NumberInput label="Maximum flow (gpm)" description="Optional: warn above this."
                  min={0} decimalScale={3} value={optional("max_flow_gpm")}
                  onChange={(v) => setOptional("max_flow_gpm", v)} />
              ) : (
                <NumberInput label="Maximum speed (mph)" description="Optional: warn above this."
                  min={0} decimalScale={1} value={optional("max_speed_mph")}
                  onChange={(v) => setOptional("max_speed_mph", v)} />
              )}
            </Group>
          </Stack>
        </ParamSection>

        <ParamSection
          title="Battery"
          explainer="Total flight time on a single charge, with a reserve percentage held back for a safe return-to-home rather than spent spraying."
          diagram={<BatteryDiagram minutes={batteryTimeMin} reservePct={batteryReservePct} />}
        >
          <Group grow>
            <NumberInput label="Battery time (min)" min={1} decimalScale={1} value={batteryTimeMin}
              onChange={(v) => set("battery_time_min", Number(v) || 0)} />
            <NumberInput label="Battery reserve (%)" min={0} max={90} decimalScale={0} value={batteryReservePct}
              onChange={(v) => set("battery_reserve_pct", Number(v) || 0)} />
          </Group>
        </ParamSection>

        <ParamSection
          title="Home position"
          explainer="The launch point the drone departs from and returns to. Search for a place or paste coordinates to get there, then click the map (or drag the marker) on the exact spot — the satellite view shows field edges and roads. If a farm boundary is available it's shown for reference. Left unset, the drone starts from the field centre."
          diagram={null}
        >
          <HomePositionMap
            lat={homeSet ? homeLat : null}
            lon={homeSet ? homeLon : null}
            onPick={(lat, lon) => onChange({ ...config, home_lat: lat, home_lon: lon })}
            onClear={() => {
              const next = { ...config };
              delete next.home_lat;
              delete next.home_lon;
              onChange(next);
            }}
            gpkgWired={isWired}
            previewUri={String(connectedInputs[gpkgInputPort || ""]?.config?.path || "")}
          />
        </ParamSection>
      </Stack>
    </ScrollArea>
  );
}

// Full-height scrollable layout, so give it the whole screen like the other
// rich panels (see StepSettingsModal, which honors this static flag).
(FlightPlanPanel as any).fullScreen = true;

// --- spray levels ----------------------------------------------------------

interface SprayLevel { name: string; from: string }

// The sprayed levels the upstream GeoPackage step produces, from its config
// (same defaults as backend/steps/geospatial/step.json and engine/config_checks.spray_levels).
function upstreamLevels(cfg: Record<string, any>): SprayLevel[] {
  const byArea = cfg.spray_metric === "area";
  if ((cfg.spray_mode ?? "binary") !== "custom") {
    return [{ name: "Yes", from: byArea ? `≥ ${cfg.min_weed_percent ?? "?"} % weed` : "any detection" }];
  }
  const names = String(cfg.spray_levels ?? "").split(/\s+/).filter(Boolean);
  const th = String(cfg.spray_thresholds ?? "").split(/\s+/).filter(Boolean);
  return names.map((name, i) => ({
    name,
    from: th[i] === undefined ? "" : byArea ? `≥ ${th[i]} % weed` : `≥ ${th[i]} detection${th[i] === "1" ? "" : "s"}`,
  }));
}

// "Low=1 High=5" -> [["Low", "1"], ["High", "5"]]; entries without "=" are kept for levelProblems.
function parseLevelRates(value: unknown): [string, string][] {
  return String(value ?? "").split(/\s+/).filter(Boolean).map((tok) => {
    const i = tok.indexOf("=");
    return i < 0 ? [tok, ""] : [tok.slice(0, i), tok.slice(i + 1)];
  });
}

function rank(order: string[], name: string): number {
  const i = order.indexOf(name);
  return i < 0 ? order.length : i;
}

// What the job refuses (generate_flight_plan.py parse_level_rates); also checked before launch
// (backend/engine/config_checks.py).
function levelProblems(text: string): string[] {
  const out: string[] = [];
  const seen = new Set<string>();
  for (const tok of text.split(/\s+/).filter(Boolean)) {
    const i = tok.indexOf("=");
    const name = i < 0 ? "" : tok.slice(0, i);
    const rate = i < 0 ? NaN : Number(tok.slice(i + 1));
    if (!name || tok.slice(i + 1) === "" || !Number.isFinite(rate)) out.push(`“${tok}” is not LEVEL=RATE (e.g. High=5).`);
    else if (rate < 0) out.push(`The rate for ${name} must not be negative.`);
    else if (seen.has(name)) out.push(`${name} is given twice.`);
    seen.add(name);
  }
  return out;
}

// --- diagrams (illustrative, proportioned from live values) ------------

// Overhead "lawnmower" spray-pass pattern. Pass count is derived from swath
// width against a fixed illustrative field size — narrower swath -> more,
// tighter passes; wider swath -> fewer, wider-spaced passes. A drone marker
// animates along the resulting path via SVG's native animateMotion, so the
// path recomputing on every keystroke doesn't need any custom JS animation loop.
function SwathDiagram({ swathFt, heightFt }: { swathFt: number; heightFt: number }) {
  const W = 200;
  const H = 140;
  const referenceFieldFt = 100; // purely illustrative scale, not a real field size
  const passes = Math.min(10, Math.max(2, Math.round(referenceFieldFt / Math.max(swathFt, 1))));
  const spacing = H / (passes - 1);

  const path = useMemo(() => {
    const points: string[] = [];
    for (let i = 0; i < passes; i++) {
      const y = i * spacing;
      const startX = i % 2 === 0 ? 0 : W;
      const endX = i % 2 === 0 ? W : 0;
      points.push(`${startX},${y.toFixed(1)}`, `${endX},${y.toFixed(1)}`);
    }
    return `M ${points.join(" L ")}`;
  }, [passes, spacing]);

  // Altitude is shown as a simple side indicator: a dashed line whose height
  // (capped) scales with flight_height_ft, next to a fixed ground line.
  const altitudePx = Math.min(50, Math.max(6, heightFt * 1.2));

  return (
    <Stack gap={4} align="center">
      <svg width={W + 40} height={H} viewBox={`-20 0 ${W + 40} ${H}`}>
        {Array.from({ length: passes }).map((_, i) => (
          <line key={i} x1={0} y1={i * spacing} x2={W} y2={i * spacing} stroke="#94a3b8" strokeWidth={1} strokeDasharray="3 3" />
        ))}
        <path d={path} fill="none" stroke="#0891b2" strokeWidth={1.5} opacity={0.5} />
        <circle r={4} fill="#0891b2">
          <animateMotion dur="4s" repeatCount="indefinite" path={path} rotate="auto" />
        </circle>
        {/* altitude indicator */}
        <line x1={-14} y1={H} x2={-14} y2={H - altitudePx} stroke="#334155" strokeWidth={2} />
        <line x1={-18} y1={H} x2={-10} y2={H} stroke="#334155" strokeWidth={2} />
      </svg>
      <Text size="xs" c="dimmed">{passes} illustrative passes · {Math.round(heightFt)} ft altitude</Text>
    </Stack>
  );
}

// Tank fill level (scaled against a fixed illustrative max) + a dripping
// droplet whose animation speed reflects nozzle flow rate.
function TankFlowDiagram({ tankGal, flowGpm }: { tankGal: number; flowGpm: number }) {
  const illustrativeMaxGal = 20;
  const fillPct = Math.min(100, Math.max(4, (tankGal / illustrativeMaxGal) * 100));
  const dripDuration = Math.max(0.3, Math.min(3, 0.06 / Math.max(flowGpm, 0.001)));

  return (
    <Stack gap={4} align="center">
      <Group gap="md" align="flex-end">
        <div style={{ width: 36, height: 70, border: "2px solid #334155", borderRadius: 4, position: "relative", overflow: "hidden", background: "#f1f5f9" }}>
          <div style={{
            position: "absolute", bottom: 0, left: 0, right: 0, height: `${fillPct}%`,
            background: "#0ea5e9", transition: "height 300ms ease",
          }} />
        </div>
        <div style={{ position: "relative", width: 16, height: 70 }}>
          <div style={{ width: 6, height: 6, borderRadius: "50%", background: "#0ea5e9", position: "absolute", left: 5, animation: `flightplan-drip ${dripDuration}s linear infinite` }} />
        </div>
      </Group>
      <Text size="xs" c="dimmed">tank fill (relative) · droplet ≈ flow rate</Text>
      <style>{`
        @keyframes flightplan-drip {
          0% { top: 0; opacity: 0; }
          10% { opacity: 1; }
          90% { opacity: 1; }
          100% { top: 60px; opacity: 0; }
        }
      `}</style>
    </Stack>
  );
}

// Battery bar with a shaded reserve zone, plus the (genuinely computed, not
// fabricated) usable spray time left after reserving that percentage.
function BatteryDiagram({ minutes, reservePct }: { minutes: number; reservePct: number }) {
  const W = 200;
  const H = 36;
  const reserveFrac = Math.min(0.9, Math.max(0, reservePct / 100));
  const usableW = W * (1 - reserveFrac);
  const usableMinutes = minutes * (1 - reserveFrac);

  return (
    <Stack gap={4} align="center">
      <svg width={W + 8} height={H}>
        <rect x={0} y={0} width={W} height={H} rx={6} fill="#f1f5f9" stroke="#334155" strokeWidth={2} />
        <rect x={2} y={2} width={Math.max(0, usableW - 4)} height={H - 4} rx={4} fill="#16a34a">
          <animate attributeName="width" to={Math.max(0, usableW - 4)} dur="300ms" fill="freeze" />
        </rect>
        <rect x={usableW} y={2} width={Math.max(0, W - usableW - 2)} height={H - 4} fill="#fca5a5" opacity={0.8} />
        <rect x={W + 1} y={H / 2 - 6} width={5} height={12} rx={1} fill="#334155" />
      </svg>
      <Text size="xs" c="dimmed">
        ≈ {usableMinutes.toFixed(1)} min usable spray time, {(minutes - usableMinutes).toFixed(1)} min reserved
      </Text>
    </Stack>
  );
}

// --- home position map ---------------------------------------------------

interface MapLibs {
  MapContainer: ComponentType<MapContainerProps & { ref?: any }>;
  TileLayer: ComponentType<TileLayerProps>;
  GeoJSON: ComponentType<GeoJSONProps & { ref?: any }>;
  Marker: ComponentType<MarkerProps & { ref?: any }>;
  useMapEvents: (handlers: Record<string, (e: any) => void>) => any;
  L: typeof LeafletNS;
}

const OSM_TILE_URL = "https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png";
const OSM_ATTRIBUTION = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors';
// Satellite imagery, so the launch spot can be picked against real field edges and roads.
const SAT_TILE_URL = "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}";
const SAT_ATTRIBUTION = "Imagery &copy; Esri, Maxar, Earthstar Geographics, and the GIS User Community";
// Place search: OpenStreetMap's Nominatim. Its usage policy allows light,
// user-initiated use (one request per search, no search-as-you-type).
const GEOCODER_URL = "https://nominatim.openstreetmap.org/search";

interface Place { label: string; lat: number; lon: number; bbox?: [[number, number], [number, number]] }

// "40.0123, -83.0456", "40.0123 -83.0456" or "40.0123° N, 83.0456° W" -> [lat, lon], else null.
function parseCoords(text: string): [number, number] | null {
  const m = text.trim().match(
    /^(-?\d+(?:\.\d+)?)\s*°?\s*([NS])?\s*[,;\s]\s*(-?\d+(?:\.\d+)?)\s*°?\s*([EW])?$/i,
  );
  if (!m) return null;
  let lat = Number(m[1]);
  let lon = Number(m[3]);
  if (m[2]?.toUpperCase() === "S") lat = -Math.abs(lat);
  if (m[4]?.toUpperCase() === "W") lon = -Math.abs(lon);
  if (!(Math.abs(lat) <= 90 && Math.abs(lon) <= 180)) return null;
  return [lat, lon];
}

async function searchPlaces(q: string, signal: AbortSignal): Promise<Place[]> {
  const url = `${GEOCODER_URL}?format=jsonv2&limit=6&q=${encodeURIComponent(q)}`;
  const res = await fetch(url, { signal, headers: { Accept: "application/json" } });
  if (!res.ok) throw new Error(`search failed (${res.status})`);
  const rows: any[] = await res.json();
  return rows.map((r) => {
    const bb = (r.boundingbox ?? []).map(Number); // [south, north, west, east]
    return {
      label: String(r.display_name),
      lat: Number(r.lat),
      lon: Number(r.lon),
      bbox: bb.length === 4 && bb.every(Number.isFinite) ? [[bb[0], bb[2]], [bb[1], bb[3]]] : undefined,
    };
  });
}

// Search box above the home map: a place name or address goes to the geocoder;
// typed coordinates are used as they are, without a request.
function PlaceSearch({ onPlace }: { onPlace: (p: Place) => void }) {
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);
  const [results, setResults] = useState<Place[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  useEffect(() => () => abortRef.current?.abort(), []);

  const run = async () => {
    const text = q.trim();
    if (!text) return;
    setError(null);
    const coords = parseCoords(text);
    if (coords) {
      setResults(null);
      onPlace({ label: text, lat: coords[0], lon: coords[1] });
      return;
    }
    abortRef.current?.abort();
    const ctl = new AbortController();
    abortRef.current = ctl;
    setBusy(true);
    try {
      const found = await searchPlaces(text, ctl.signal);
      setResults(found);
      if (!found.length) setError("No places found. Try a town, road or address, or paste coordinates.");
    } catch (e: any) {
      if (e?.name !== "AbortError") setError(`Search failed: ${e?.message ?? e}. You can still paste coordinates.`);
    } finally {
      if (abortRef.current === ctl) setBusy(false);
    }
  };

  return (
    <Stack gap={4}>
      <TextInput
        size="xs"
        placeholder="Search a place or address, or paste coordinates (e.g. 40.0130, -83.0430)"
        value={q}
        onChange={(e) => { setQ(e.currentTarget.value); setResults(null); setError(null); }}
        onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); run(); } }}
        leftSection={busy ? <Loader size={12} /> : <IconSearch size={14} />}
        rightSectionWidth={q ? 56 : 0}
        rightSection={q ? (
          <Group gap={0} wrap="nowrap">
            <ActionIcon size="sm" variant="subtle" aria-label="Search" onClick={run}><IconSearch size={14} /></ActionIcon>
            <ActionIcon size="sm" variant="subtle" color="gray" aria-label="Clear"
              onClick={() => { setQ(""); setResults(null); setError(null); }}><IconX size={14} /></ActionIcon>
          </Group>
        ) : null}
      />
      {error && <Text size="xs" c="orange">{error}</Text>}
      {results && results.length > 0 && (
        <Stack gap={0} style={{ border: "1px solid #e2e8f0", borderRadius: 6, maxHeight: 180, overflowY: "auto" }}>
          {results.map((r, i) => (
            <Button key={i} variant="subtle" color="dark" size="compact-sm" justify="flex-start" fw={400}
              styles={{ label: { whiteSpace: "normal", textAlign: "left" } }} h="auto" py={4}
              onClick={() => { onPlace(r); setResults(null); setQ(r.label); }}>
              <Text size="xs">{r.label}</Text>
            </Button>
          ))}
          <Text size="10px" c="dimmed" px="xs" py={2}>Search by OpenStreetMap Nominatim</Text>
        </Stack>
      )}
    </Stack>
  );
}

// Great-circle distance in km.
function distanceKm(a: [number, number], b: [number, number]): number {
  const r = Math.PI / 180;
  const dLat = (b[0] - a[0]) * r;
  const dLon = (b[1] - a[1]) * r;
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(a[0] * r) * Math.cos(b[0] * r) * Math.sin(dLon / 2) ** 2;
  return 2 * 6371 * Math.asin(Math.sqrt(h));
}
const FAR_HOME_KM = 2; // same limit the job warns at (generate_flight_plan.py FAR_HOME_FT)

function HomePositionMap({
  lat, lon, onPick, onClear, gpkgWired, previewUri,
}: {
  lat: number | null;
  lon: number | null;
  onPick: (lat: number, lon: number) => void;
  onClear: () => void;
  gpkgWired: boolean;
  previewUri: string;
}) {
  const [libs, setLibs] = useState<MapLibs | null>(null);
  useEffect(() => {
    let cancelled = false;
    (async () => {
      const [rl, leafletMod] = await Promise.all([import("react-leaflet"), import("leaflet")]);
      const L = ((leafletMod as any).default ?? leafletMod) as typeof LeafletNS;
      delete (L.Icon.Default.prototype as any)._getIconUrl;
      L.Icon.Default.mergeOptions({ iconRetinaUrl: markerIcon2x, iconUrl: markerIcon, shadowUrl: markerShadow });
      if (!cancelled) {
        setLibs({
          MapContainer: rl.MapContainer as any,
          TileLayer: rl.TileLayer,
          GeoJSON: rl.GeoJSON as any,
          Marker: rl.Marker as any,
          useMapEvents: rl.useMapEvents,
          L,
        });
      }
    })();
    return () => { cancelled = true; };
  }, []);

  // Best-effort farm boundary overlay, via the wired GeoPackage's own
  // resolved URI (design-time or run-resolved — see previewUri's origin in
  // FlightPlanPanel) and /api/geospatial-preview/... — NOT the run-scoped
  // /api/pipeline-runs/{run_id}/geospatial/... resource, which finds "any
  // node in this run producing a geopackage": in a run with more than one
  // (this step's own "flight_gpkg" output counts too, on top of whatever
  // feeds this step's "gpkg" input), that lookup can't know which one this
  // map is even trying to preview. Going through the wired URI directly
  // sidesteps the ambiguity — same fix as geospatialMap.tsx's data fetch.
  // Silently absent if nothing's wired yet, there's no boundary layer, or
  // the fetch fails — this is reference context, not a blocker.
  const [boundary, setBoundary] = useState<any | null>(null);
  useEffect(() => {
    if (!gpkgWired || !previewUri) return;
    let cancelled = false;
    apiFetch(`/api/geospatial-preview/geojson/farm_boundary?uri=${encodeURIComponent(previewUri)}`)
      .then((res) => (res.ok ? res.json() : null))
      .then((data) => { if (!cancelled && data) setBoundary(data); })
      .catch(() => {});
    return () => { cancelled = true; };
  }, [gpkgWired, previewUri]);

  const mapRef = useRef<any>(null);
  useEffect(() => {
    if (!libs || !mapRef.current || !boundary) return;
    const bounds = libs.L.geoJSON(boundary).getBounds();
    if (bounds.isValid()) mapRef.current.fitBounds(bounds, { padding: [24, 24] });
  }, [libs, boundary]);

  const [basemap, setBasemap] = useState<"satellite" | "map">("satellite");
  const [locating, setLocating] = useState(false);
  const [locateError, setLocateError] = useState<string | null>(null);

  // A place from the search: show it and put the home marker there, to fine-tune by click or drag.
  const goToPlace = (p: Place) => {
    const map = mapRef.current;
    if (map) {
      if (p.bbox) map.fitBounds(p.bbox, { maxZoom: 17, padding: [16, 16] });
      else map.setView([p.lat, p.lon], 17);
    }
    onPick(Number(p.lat.toFixed(6)), Number(p.lon.toFixed(6)));
  };
  const useMyLocation = () => {
    if (!navigator.geolocation) { setLocateError("This browser can't share its location."); return; }
    setLocating(true);
    setLocateError(null);
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setLocating(false);
        goToPlace({ label: "My location", lat: pos.coords.latitude, lon: pos.coords.longitude });
      },
      (err) => { setLocating(false); setLocateError(`Location unavailable: ${err.message}`); },
      { enableHighAccuracy: true, timeout: 10000 },
    );
  };

  if (!libs) {
    return <Text size="xs" c="dimmed">Loading map…</Text>;
  }

  const { MapContainer, TileLayer, GeoJSON, Marker, useMapEvents } = libs;
  const isSet = lat !== null && lon !== null;
  const center: [number, number] = isSet ? [lat, lon] : [40.0, -83.0];
  const bounds = boundary ? libs.L.geoJSON(boundary).getBounds() : null;
  const fieldCentre: [number, number] | null = bounds && bounds.isValid()
    ? [bounds.getCenter().lat, bounds.getCenter().lng] : null;
  const farKm = isSet && fieldCentre ? distanceKm([lat, lon], fieldCentre) : 0;

  function ClickHandler() {
    useMapEvents({ click: (e: any) => onPick(Number(e.latlng.lat.toFixed(6)), Number(e.latlng.lng.toFixed(6))) });
    return null;
  }

  return (
    <Stack gap={6}>
      <PlaceSearch onPlace={goToPlace} />
      <Group gap="xs">
        <SegmentedControl size="xs" value={basemap} onChange={(v) => setBasemap(v as "satellite" | "map")}
          data={[{ value: "satellite", label: "Satellite" }, { value: "map", label: "Map" }]} />
        {fieldCentre && (
          <Button size="compact-xs" variant="light" leftSection={<IconFocus2 size={14} />}
            onClick={() => bounds && mapRef.current?.fitBounds(bounds, { padding: [24, 24] })}>
            Go to field
          </Button>
        )}
        {isSet && (
          <Button size="compact-xs" variant="light" onClick={() => mapRef.current?.setView([lat as number, lon as number], 18)}>
            Go to home point
          </Button>
        )}
        <Button size="compact-xs" variant="light" leftSection={<IconCurrentLocation size={14} />}
          loading={locating} onClick={useMyLocation}>
          My location
        </Button>
      </Group>
      {locateError && <Text size="xs" c="orange">{locateError}</Text>}
      <div style={{ height: 340, borderRadius: 8, overflow: "hidden", border: "1px solid #e2e8f0" }}>
        <MapContainer ref={mapRef} center={center} zoom={isSet ? 17 : boundary ? 2 : 13} maxZoom={20}
          style={{ height: "100%", width: "100%", cursor: "crosshair" }}>
          {basemap === "satellite" ? (
            <TileLayer key="sat" url={SAT_TILE_URL} attribution={SAT_ATTRIBUTION} maxNativeZoom={18} maxZoom={20} />
          ) : (
            <TileLayer key="osm" url={OSM_TILE_URL} attribution={OSM_ATTRIBUTION} maxNativeZoom={19} maxZoom={20} />
          )}
          {boundary && (
            <GeoJSON key={basemap} data={boundary}
              style={() => ({ color: basemap === "satellite" ? "#facc15" : "#334155", weight: 2, fill: false, dashArray: "6 4" })} />
          )}
          {isSet ? (
            <Marker
              position={[lat, lon]}
              draggable
              eventHandlers={{
                dragend: (e: any) => {
                  const p = e.target.getLatLng();
                  onPick(Number(p.lat.toFixed(6)), Number(p.lng.toFixed(6)));
                },
              }}
            />
          ) : null}
          <ClickHandler />
        </MapContainer>
      </div>
      <Group gap="lg">
        {isSet ? (
          <>
            <Text size="xs" c="dimmed">Lat: <b>{lat.toFixed(6)}</b></Text>
            <Text size="xs" c="dimmed">Lon: <b>{lon.toFixed(6)}</b></Text>
            <Button size="compact-xs" variant="subtle" onClick={onClear}>Use the field centre instead</Button>
          </>
        ) : (
          <Text size="xs" c="dimmed">Not set — the drone starts from the <b>field centre</b>. Click the map to pick a point.</Text>
        )}
        {!boundary && gpkgWired && <Badge size="xs" variant="light" color="gray">No farm boundary preview available</Badge>}
      </Group>
      {farKm > FAR_HOME_KM && (
        <Alert color="orange" variant="light" p="xs">
          <Text size="xs">
            The home point is {farKm.toFixed(1)} km from the field. Pick a point at the field, or use the field centre.
          </Text>
        </Alert>
      )}
    </Stack>
  );
}
