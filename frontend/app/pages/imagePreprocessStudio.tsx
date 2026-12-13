import { useCallback, useEffect, useMemo, useRef, useState, Suspense, lazy } from "react";
import { Group, TextInput, Button, Loader, Stack, Popover, Select, Paper, Text, Alert, CloseButton, Progress, Overlay, Center, Switch, Modal, Code } from "@mantine/core";
import { IconDeviceFloppy, IconSettings, IconAlertTriangle, IconCheck, IconFiles } from "@tabler/icons-react";
import { notifications } from "@mantine/notifications";
import type { StepPanelProps } from "./types";
import { apiFetch } from "../lib/api";
import { TAPIS_SYSTEMS, resolveWiredLocation } from "../lib/tapis";
import TapisDirectoryBrowser, { parentOf } from "../components/TapisDirectoryBrowser";
import TapisPathField from "../components/TapisPathField";
// Type-only imports — erased at build, so the heavy opencv-js package is NOT
// pulled into the SSR bundle. The runtime component is loaded lazily below.
import type { FileSource, RemoteFile } from "@icicle-ai/opencv-image-playground";
import type { Pipeline } from "@icicle-ai/opencv-image-playground-core";
import { useDefaultSystem } from "../lib/runDefaults";

// Client-only load of the OpenCV playground (bundles opencv-js WASM + uses
// browser APIs; must never import/render during server render).
const ImagePlayground = lazy(async () => {
  const mod = await import("@icicle-ai/opencv-image-playground");
  return { default: mod.ImagePlayground };
});

// apiFetch, not a bare fetch: it carries whichever credential this deployment
// uses — the session cookie standalone, the host's X-Tapis-Token when embedded.
const studioFetch = (path: string, init?: RequestInit) => apiFetch(path, init);

// Height of the playground's own AppShell header (its `header: { height: 52 }`).
const PLAYGROUND_HEADER_PX = 52;

// Same image test as TapisDirectoryBrowser; everything else is a "non-image" file.
const IMAGE_EXT = /\.(jpe?g|png|bmp|tiff?|webp|gif)$/i;

const qs = (system: string, path: string) =>
  `system=${encodeURIComponent(system)}&path=${encodeURIComponent(path)}`;

export default function ImagePreprocessStudioPanel({ config, onChange, step, connectedInputs, onSave, setBeforeSave }: StepPanelProps) {
  const defaultSystem = useDefaultSystem();
  // Render the playground only after mount so its opencv-js WASM never runs on
  // the server.
  const [mounted, setMounted] = useState(false);
  useEffect(() => setMounted(true), []);

  const field = (key: string) => String(config[key] ?? step.config_schema[key]?.default ?? "");
  const setField = (key: string, value: string) => onChange({ ...config, [key]: value });

  // Directory wired into the step's image_dir input (from an upstream source
  // node's `path`), used as the browse root when the user hasn't picked one.
  // resolveWiredLocation pulls the system OFF the wired value itself
  // (CustomNode's resolveOutputPath returns a full tapis://system/path URI
  // for a wired source-like node) rather than assuming it shares whatever
  // `system` below defaults to.
  const imageInputPort = step.inputs.find((p) => p.data_type === "image_dir")?.port_name;
  const wiredLocation = imageInputPort ? resolveWiredLocation(connectedInputs[imageInputPort]) : null;
  const wiredDir = wiredLocation?.path;

  // System: explicit user pick > the wired directory's own system > shared
  // default. Falling straight to DEFAULT_TAPIS_SYSTEM regardless of a wired
  // input was the "browsing a wired directory silently uses the wrong
  // system" bug — this `system` value is shared for browsing sourceDir below
  // AND for where operations.json gets saved.
  const system = String(config.source_system ?? "") || wiredLocation?.system || defaultSystem;

  // A browsed source_dir (and the image remembered with it) only holds while
  // the wiring it was picked under is unchanged. Without this, ANY earlier
  // browse pinned source_dir forever: re-wiring the input to another directory
  // moved `system` (which follows the wire) but left the path on the old
  // folder. A browse records the wired location it was made against
  // (source_dir_wired_from); when that no longer matches, the wire wins again.
  // Configs saved before that key existed count as still valid only if the
  // browsed folder sits inside the currently wired one.
  const trimSlash = (p: string) => p.replace(/\/+$/, "");
  const wiredKey = wiredLocation ? `${wiredLocation.system}:${trimSlash(wiredLocation.path)}` : "";
  const browsedDir = String(config.source_dir ?? "");
  const browseStillValid = (() => {
    if (!browsedDir) return false;
    if (!wiredLocation) return true;
    if (config.source_dir_wired_from !== undefined) return config.source_dir_wired_from === wiredKey;
    const wired = trimSlash(wiredLocation.path);
    const browsed = trimSlash(browsedDir);
    return browsed === wired || browsed.startsWith(`${wired}/`);
  })();

  // Source dir precedence: browsed value (still valid for this wiring) > wired
  // input > schema default.
  const sourceDir =
    (browseStillValid ? browsedDir : "") ||
    String(wiredDir ?? "") ||
    String(step.config_schema.source_dir?.default ?? "");
  const pipelinePath = field("pipeline_path");

  // Where "Save operations.json" actually writes.
  //
  // An explicit pipeline path wins. Blank falls back to operations.json beside
  // the images in the source directory — previously a blank path just refused
  // to save at all, which read as the button doing nothing. Blank still means
  // "auto" for the RUN (the pre-submit handler writes to the step's archive
  // dir); this fallback only decides where a MANUAL save lands.
  const saveTarget = useMemo(() => {
    const explicit = pipelinePath.trim();
    if (explicit) return explicit;
    const dir = sourceDir.trim().replace(/\/+$/, "");
    return dir ? `${dir}/operations.json` : "";
  }, [pipelinePath, sourceDir]);

  // Keep the latest config reachable WITHOUT re-rendering the (expensive)
  // playground on every keystroke. Typing in the path/system fields updates
  // `config`, but the memoized <ImagePlayground> below stays stable.
  const configRef = useRef(config);
  configRef.current = config;

  // onProgress reports bytes as they arrive (total is 0 when the response has
  // no Content-Length). Note the backend pulls the whole file from Tapis before
  // replying, so there's a silent wait before the first byte.
  const fetchImage = async (
    sys: string,
    path: string,
    mimeType?: string,
    onProgress?: (loaded: number, total: number) => void
  ): Promise<File> => {
    const res = await studioFetch(`/api/tapis-files/content?${qs(sys, path)}`);
    if (!res.ok) throw new Error(String(res.status));
    const name = path.split("/").pop() || path;
    const type = res.headers.get("content-type") || mimeType || "application/octet-stream";
    if (!onProgress || !res.body) {
      const blob = await res.blob();
      return new File([blob], name, { type: blob.type || type });
    }
    const total = Number(res.headers.get("content-length")) || 0;
    const reader = res.body.getReader();
    const chunks: Uint8Array[] = [];
    let loaded = 0;
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      chunks.push(value);
      loaded += value.length;
      onProgress(loaded, total);
    }
    return new File(chunks as BlobPart[], name, { type });
  };

  // The image last worked on, remembered on the node config so reopening the
  // studio brings it back alongside the saved `operations`. Captured once at
  // mount: the restore below consumes it a single time.
  // Skipped when the wiring has moved on: the remembered image belongs to the
  // old directory.
  const restoreRef = useRef<{ system: string; path: string } | null>(
    config.last_image_path && (browseStillValid || !wiredLocation)
      ? { system: String(config.last_image_system || system), path: String(config.last_image_path) }
      : null
  );

  // Loading overlay for a restore, shown from mount until the remembered image
  // is on screen: the playground bundle loading, the download, then decoding.
  type RestoreStatus =
    | { phase: "opening" }
    | { phase: "downloading"; loaded: number; total: number }
    | { phase: "rendering" };
  const [restoreStatus, setRestoreStatus] = useState<RestoreStatus | null>(
    restoreRef.current ? { phase: "opening" } : null
  );
  const restoreName = String(config.last_image_path ?? "").split("/").pop() || "image";

  // Custom FileSource: pickFile() opens the directory browser and resolves the
  // chosen image as a File (fetched from Tapis via the backend proxy). While a
  // restore is pending it resolves the remembered image instead, without
  // opening the browser.
  const [browserOpen, setBrowserOpen] = useState(false);
  const resolverRef = useRef<((f: File | null) => void) | null>(null);

  const dirSource: FileSource = useMemo(
    () => ({
      id: "input-dir",
      label: "Input directory",
      pickFile: () => {
        const restore = restoreRef.current;
        if (restore) {
          restoreRef.current = null;
          setRestoreStatus({ phase: "downloading", loaded: 0, total: 0 });
          return fetchImage(restore.system, restore.path, undefined, (loaded, total) =>
            setRestoreStatus({ phase: "downloading", loaded, total })
          )
            .then((file) => {
              setRestoreStatus({ phase: "rendering" });
              return file;
            })
            .catch(() => {
              setRestoreStatus(null);
              notifications.show({ color: "red", message: `Could not reopen last image ${restore.path}` });
              return null;
            });
        }
        return new Promise<File | null>((resolve) => {
          resolverRef.current = resolve;
          setBrowserOpen(true);
        });
      },
    }),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    []
  );

  // The playground holds the loaded image in internal state and only exposes
  // its own "Open image" button as the way in (no initial-image prop), so a
  // restore clicks that button once it renders; pickFile above answers it.
  const containerRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const root = containerRef.current;
    if (!root || !restoreRef.current) return;
    const tryOpen = () => {
      const btn = Array.from(root.querySelectorAll("button")).find(
        (b) => b.textContent?.trim() === "Open image"
      );
      if (!btn) return false;
      btn.click();
      return true;
    };
    if (tryOpen()) return;
    const observer = new MutationObserver(() => {
      if (tryOpen()) observer.disconnect();
    });
    observer.observe(root, { childList: true, subtree: true });
    return () => observer.disconnect();
  }, []);

  // The restore is done once the playground actually shows the image (an <img>
  // appears after it decodes). Capped so a library change can never leave the
  // overlay up for good.
  const opening = restoreStatus?.phase === "opening";
  useEffect(() => {
    if (!opening) return;
    const timer = setTimeout(() => setRestoreStatus(null), 30000);
    return () => clearTimeout(timer);
  }, [opening]);

  const rendering = restoreStatus?.phase === "rendering";
  useEffect(() => {
    const root = containerRef.current;
    if (!rendering || !root) return;
    const done = () => setRestoreStatus(null);
    if (root.querySelector("img")) return done();
    const observer = new MutationObserver(() => {
      if (root.querySelector("img")) done();
    });
    observer.observe(root, { childList: true, subtree: true });
    const timer = setTimeout(done, 15000);
    return () => {
      observer.disconnect();
      clearTimeout(timer);
    };
  }, [rendering]);

  const finishPick = async (remote: RemoteFile) => {
    setBrowserOpen(false);
    // The folder we browsed becomes the (read-only) source directory, and the
    // image itself is remembered for the next time the studio opens.
    onChange({
      ...configRef.current,
      source_dir: parentOf(remote.path),
      last_image_path: remote.path,
      last_image_system: system,
      source_dir_wired_from: wiredKey,
    });
    try {
      resolverRef.current?.(await fetchImage(system, remote.path, remote.mimeType));
    } catch {
      notifications.show({ color: "red", message: `Could not load ${remote.name}` });
      resolverRef.current?.(null);
    } finally {
      resolverRef.current = null;
    }
  };

  const cancelPick = () => {
    setBrowserOpen(false);
    resolverRef.current?.(null);
    resolverRef.current = null;
  };

  const handlePipelineChange = useCallback(
    (p: Pipeline) => onChange({ ...configRef.current, operations: p }),
    [onChange]
  );

  // The playground is uncontrolled after mount, so capture its initial pipeline
  // once; then memoize the element so unrelated field edits don't re-render it.
  const initialPipelineRef = useRef(config.operations as Pipeline | undefined);
  const playground = useMemo(
    () => (
      <ImagePlayground
        title="Image Preprocessing Studio"
        fileSources={[dirSource]}
        initialPipeline={initialPipelineRef.current}
        onPipelineChange={handlePipelineChange}
      />
    ),
    [dirSource, handlePipelineChange]
  );

  // The job writes only the images it transforms, so anything else in the
  // source directory (YOLO .txt labels, classes.txt, data.yaml, COCO .json) is
  // silently left behind unless copy_all_files is on. Look for such files so the
  // toolbar can warn and offer the switch right where the user sees it. The
  // listing API is one level deep, so check the source dir and its immediate
  // subfolders (labels/, annotations/, ...) — enough for the usual dataset
  // layouts without walking a whole tree from the browser.
  const copyAllFiles = Boolean(config.copy_all_files ?? step.config_schema.copy_all_files?.default);
  const [otherFiles, setOtherFiles] = useState<string[]>([]);
  useEffect(() => {
    const dir = sourceDir.trim().replace(/\/+$/, "");
    setOtherFiles([]);
    if (!system || !dir) return;
    let cancelled = false;
    const list = async (path: string): Promise<RemoteFile[]> => {
      const res = await studioFetch(`/api/tapis-files/list?${qs(system, path)}`);
      return res.ok ? ((await res.json()).result || []) : [];
    };
    const isOther = (e: RemoteFile) =>
      e.type === "file" && !IMAGE_EXT.test(e.name) && !(e.mimeType || "").startsWith("image/") &&
      e.name !== "operations.json";
    (async () => {
      try {
        const top = await list(dir);
        const found = top.filter(isOther).map((e) => e.name);
        const subdirs = top.filter((e) => e.type === "dir").slice(0, 10);
        const nested = await Promise.all(subdirs.map((d) => list(`${dir}/${d.name}`).catch(() => [])));
        nested.forEach((entries, i) =>
          entries.filter(isOther).forEach((e) => found.push(`${subdirs[i].name}/${e.name}`))
        );
        if (!cancelled) setOtherFiles(found);
      } catch {
        // A failed scan just means no warning; the switch only adds files.
      }
    })();
    return () => { cancelled = true; };
  }, [system, sourceDir]);

  // Manual save to a chosen location. NOT what feeds the job any more — the run
  // writes operations.json itself from `config.operations`, so a pipeline built
  // here reaches the job whether or not this button is ever pressed. Kept for
  // exporting the pipeline somewhere of your own choosing.
  const [saving, setSaving] = useState(false);
  // Save result shown INLINE in the toolbar below, not only as a notification.
  // This panel is a full-screen modal that paints its own toolbar at z-index
  // 10001; a toast is easy to miss behind it, and "did that save or not?" is
  // exactly the question this button has to answer unambiguously.
  const [saveError, setSaveError] = useState<string | null>(null);
  const [savedTo, setSavedTo] = useState<string | null>(null);

  // What "saved" means for the close prompt below: the pipeline as it was last
  // written to a file, kept on the node config so it holds across reopening.
  // Unsaved = there is at least one operation and it differs from that copy.
  const opsJson = JSON.stringify(config.operations ?? {});
  const hasOps = ((config.operations as Pipeline | undefined)?.steps?.length ?? 0) > 0;
  const opsUnsaved = hasOps && config.operations_saved_json !== opsJson;

  // Write the current pipeline to `target` on `system`, and record it as saved.
  // Throws with Tapis's own message on failure.
  const uploadOperations = async (target: string) => {
    const current = configRef.current;
    const res = await studioFetch(`/api/tapis-files/upload`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        system,
        path: target,
        content: JSON.stringify(current.operations ?? {}, null, 2),
      }),
    });
    if (!res.ok) {
      const e = await res.json().catch(() => ({}));
      throw new Error(e.detail || `HTTP ${res.status} ${res.statusText}`.trim());
    }
    onChange({
      ...current,
      operations_saved_json: JSON.stringify(current.operations ?? {}),
      operations_saved_to: target,
      operations_saved_system: system,
    });
  };

  const savePipeline = async () => {
    setSaveError(null);
    setSavedTo(null);

    if (!system) {
      setSaveError("Pick a Tapis system first (top-left of this toolbar).");
      return;
    }
    if (!saveTarget) {
      setSaveError(
        "Nowhere to save yet. Browse to an image to set the source directory, " +
          "or open Paths and type a full path including the filename."
      );
      return;
    }
    // A directory-looking target would upload under a filename Tapis derives
    // from the trailing segment, i.e. not operations.json. Catch it here rather
    // than let the file land somewhere surprising.
    if (saveTarget.endsWith("/")) {
      setSaveError(`"${saveTarget}" is a directory. Include the filename, e.g. ${saveTarget}operations.json`);
      return;
    }

    setSaving(true);
    try {
      await uploadOperations(saveTarget);
      setSavedTo(saveTarget);
      notifications.show({ color: "green", message: `Saved to ${saveTarget}` });
    } catch (err: any) {
      const message = err?.message || "Could not save (network error).";
      setSaveError(message);
      notifications.show({ color: "red", title: "Save failed", message });
    } finally {
      setSaving(false);
    }
  };

  // "Save & Close" with operations never written to a file: hold the close and
  // ask for a folder to put operations.json in first (see setBeforeSave).
  const [closePromptOpen, setClosePromptOpen] = useState(false);
  const [promptDir, setPromptDir] = useState("");
  const [promptSaving, setPromptSaving] = useState(false);
  const [promptError, setPromptError] = useState<string | null>(null);

  // The guard is registered once; it reads the latest state through refs.
  const opsUnsavedRef = useRef(opsUnsaved);
  opsUnsavedRef.current = opsUnsaved;
  const defaultPromptDirRef = useRef("");
  defaultPromptDirRef.current =
    (config.operations_saved_system === system && config.operations_saved_to
      ? parentOf(String(config.operations_saved_to))
      : "") ||
    (saveTarget ? parentOf(saveTarget) : "");
  useEffect(() => {
    if (!setBeforeSave) return;
    setBeforeSave(() => {
      if (!opsUnsavedRef.current) return true;
      setPromptDir(defaultPromptDirRef.current);
      setPromptError(null);
      setClosePromptOpen(true);
      return false;
    });
    return () => setBeforeSave(null);
  }, [setBeforeSave]);

  // onSave() once the config change from the same handler has landed: called
  // straight after onChange() it would still persist the previous config (the
  // modal hands down a fresh onSave closure on its next render). Same pattern
  // as smartLabeler's schedulePersist.
  const [persistTick, setPersistTick] = useState(0);
  const pendingPersistRef = useRef(false);
  const persistAndClose = () => {
    pendingPersistRef.current = true;
    setPersistTick((t) => t + 1);
  };
  useEffect(() => {
    if (!pendingPersistRef.current) return;
    pendingPersistRef.current = false;
    onSave();
  }, [persistTick, onSave]);

  const promptTarget = promptDir.trim() ? `${promptDir.trim().replace(/\/+$/, "")}/operations.json` : "";

  const saveFromPrompt = async () => {
    setPromptError(null);
    if (!system) {
      setPromptError("Pick a Tapis system first (top-left of the studio toolbar).");
      return;
    }
    if (!promptTarget) {
      setPromptError("Choose or type a folder to save operations.json in.");
      return;
    }
    setPromptSaving(true);
    try {
      await uploadOperations(promptTarget);
      notifications.show({ color: "green", message: `Saved to ${promptTarget}` });
      setClosePromptOpen(false);
      persistAndClose();
    } catch (err: any) {
      setPromptError(err?.message || "Could not save (network error).");
    } finally {
      setPromptSaving(false);
    }
  };

  // The toolbar floats over the playground's right sidebar (its pipeline
  // steps). Alone it fits inside the 52px header, but a save result or the
  // non-image warning makes it taller and it would cover the first steps. So
  // while it reaches past the header, start the sidebar below it instead;
  // the sidebar's top/height otherwise come from Mantine's header offset.
  const toolbarRef = useRef<HTMLDivElement>(null);
  const [asideTop, setAsideTop] = useState<number | null>(null);
  useEffect(() => {
    const el = toolbarRef.current;
    if (!el) return;
    const measure = () => {
      const bottom = Math.ceil(el.getBoundingClientRect().bottom) + 8;
      setAsideTop(bottom > PLAYGROUND_HEADER_PX ? bottom : null);
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  return (
    <div ref={containerRef} data-preprocess-studio style={{ height: "100%" }}>
      {asideTop !== null && (
        <style>{`[data-preprocess-studio] .mantine-AppShell-aside {
          top: ${asideTop}px !important;
          height: calc(100dvh - ${asideTop}px) !important;
        }`}</style>
      )}
      {mounted ? (
        <Suspense fallback={<Group justify="center" p="xl"><Loader /></Group>}>
          {playground}
        </Suspense>
      ) : (
        <Group justify="center" p="xl"><Loader /></Group>
      )}

      {restoreStatus && (
        <Overlay fixed zIndex={10000} backgroundOpacity={0.55} blur={2}>
          <Center h="100%">
            <Paper shadow="md" p="lg" radius="md" withBorder w={380}>
              <Stack gap="sm">
                <Group gap="xs" wrap="nowrap">
                  <Loader size="sm" />
                  <Text fw={600} size="sm">Restoring your last session</Text>
                </Group>
                {(() => {
                  const st = restoreStatus;
                  const pct =
                    st.phase === "downloading" && st.total > 0
                      ? Math.min(100, Math.round((st.loaded / st.total) * 100))
                      : null;
                  const mb = (n: number) => `${(n / 1048576).toFixed(1)} MB`;
                  const message =
                    st.phase === "opening"
                      ? "Starting the image studio…"
                      : st.phase === "rendering"
                        ? `Applying your saved operations to ${restoreName}…`
                        : st.loaded === 0
                          ? `Fetching ${restoreName} from Tapis…`
                          : `Downloading ${restoreName} — ${mb(st.loaded)}${st.total ? ` of ${mb(st.total)}` : ""}`;
                  return (
                    <>
                      <Progress
                        value={pct ?? 100}
                        animated={pct === null}
                        striped={pct === null}
                        size="md"
                      />
                      <Text size="xs" c="dimmed" style={{ wordBreak: "break-word" }}>
                        {message}
                        {pct !== null ? ` (${pct}%)` : ""}
                      </Text>
                    </>
                  );
                })()}
              </Stack>
            </Paper>
          </Center>
        </Overlay>
      )}

      {/* Our own floating toolbar. Rendered by us on every state change, so the
          system Select stays interactive — the library's headerActions did not
          re-render reactively, which made the dropdown go stale after one pick. */}
      <Paper
        ref={toolbarRef}
        shadow="sm"
        p={6}
        radius="md"
        withBorder
        style={{ position: "fixed", top: 12, right: 16, zIndex: 10001 }}
      >
        <Group gap="xs" wrap="nowrap">
          <Select
            size="xs"
            placeholder="Tapis system"
            data={TAPIS_SYSTEMS}
            value={system}
            onChange={(v) => setField("source_system", v ?? "")}
            allowDeselect={false}
            w={180}
            comboboxProps={{ withinPortal: true, zIndex: 10002 }}
          />
          <Popover width={360} position="bottom-end" withinPortal zIndex={10002} shadow="md">
            <Popover.Target>
              <Button size="xs" variant="light" leftSection={<IconSettings size={14} />}>
                Paths
              </Button>
            </Popover.Target>
            <Popover.Dropdown>
              <Stack gap="xs">
                <TextInput
                  label="Source directory"
                  description="Set by browsing images — not edited directly."
                  value={sourceDir}
                  readOnly
                  variant="filled"
                />
                {/* Optional since the RUN writes operations.json itself, from
                    the `operations` pipeline stored on this node's config (see
                    _image_preprocess_studio_presubmit). Before that, leaving
                    this blank meant the job staged a file nobody had ever
                    written — and the placeholder went out unsubstituted, since
                    a schema field with no default never reaches the render
                    context. Kept as an override for putting the file somewhere
                    specific, or pointing at one maintained outside this app. */}
                <TextInput
                  label="Pipeline path (operations.json target)"
                  description={
                    "Enter the FULL path including the filename — e.g. " +
                    `${(sourceDir || "/home/you/data").replace(/\/+$/, "")}/operations.json. ` +
                    "Leave blank to save beside your images; the run always writes its " +
                    "own copy to this step's archive dir either way."
                  }
                  styles={{ description: { overflowWrap: "anywhere" } }}
                  placeholder={saveTarget || "/full/path/to/operations.json"}
                  value={pipelinePath}
                  onChange={(e) => setField("pipeline_path", e.currentTarget.value)}
                />
                {/* The single most useful line here: where the button will
                    actually write, resolved the same way savePipeline resolves
                    it, so "blank" is never a mystery. */}
                <Text size="xs" c={saveTarget ? "dimmed" : "orange"} style={{ overflowWrap: "anywhere" }}>
                  {saveTarget
                    ? `Save writes to: ${saveTarget}`
                    : "No target yet — browse to an image, or type a full path above."}
                </Text>
              </Stack>
            </Popover.Dropdown>
          </Popover>
          <Button
            size="xs"
            leftSection={<IconDeviceFloppy size={14} />}
            loading={saving}
            onClick={savePipeline}
          >
            Save operations.json
          </Button>
        </Group>

        {/* Inline result, in the toolbar itself. A notification is also fired,
            but this panel is a full-screen modal painting at z-index 10001, so
            a toast can land behind it — this is the copy the user is certain
            to see. Errors stay until the next attempt; the Tapis message is
            shown verbatim because it names the actual cause (bad path, no
            permission, expired token). */}
        {(saveError || savedTo) && (
          <Alert
            mt={6}
            py={6}
            px={8}
            variant="light"
            color={saveError ? "red" : "green"}
            icon={saveError ? <IconAlertTriangle size={16} /> : <IconCheck size={16} />}
            title={saveError ? "Could not save operations.json" : "Saved"}
            styles={{ title: { fontSize: 12, marginBottom: 2 }, body: { maxWidth: 420 } }}
          >
            <Group justify="space-between" align="flex-start" wrap="nowrap" gap="xs">
              <Text size="xs" style={{ wordBreak: "break-word" }}>
                {saveError ?? savedTo}
              </Text>
              <CloseButton
                size="xs"
                aria-label="Dismiss"
                onClick={() => { setSaveError(null); setSavedTo(null); }}
              />
            </Group>
          </Alert>
        )}

        {/* The switch is always here; it gets a warning around it when the
            source holds non-image files that would otherwise be left out,
            or a reminder of what it does once it's on. */}
        {(() => {
          const copySwitch = (
            <Switch
              size="xs"
              label="Copy all files"
              description={
                otherFiles.length > 0 || copyAllFiles
                  ? undefined
                  : "Also copy labels and other non-image files to the output."
              }
              checked={copyAllFiles}
              onChange={(e) => onChange({ ...config, copy_all_files: e.currentTarget.checked })}
            />
          );
          if (otherFiles.length === 0 && !copyAllFiles) {
            return <div style={{ marginTop: 6, padding: "0 4px" }}>{copySwitch}</div>;
          }
          return (
            <Alert
              mt={6}
              py={6}
              px={8}
              variant="light"
              color={copyAllFiles ? "blue" : "yellow"}
              icon={copyAllFiles ? <IconFiles size={16} /> : <IconAlertTriangle size={16} />}
              title={
                copyAllFiles
                  ? "All files will be copied to the output"
                  : `${otherFiles.length} non-image file${otherFiles.length === 1 ? "" : "s"} won't reach the output`
              }
              styles={{ title: { fontSize: 12, marginBottom: 2 }, body: { maxWidth: 420 } }}
            >
              <Stack gap={6}>
                <Text size="xs">
                  {copyAllFiles
                    ? "Labels and other files are copied unchanged next to the processed images. " +
                      "Crop, rotate, flip or padding would leave label coordinates out of place."
                    : "Only processed images are written by default, so labels and other files " +
                      `(e.g. ${otherFiles.slice(0, 3).join(", ")}) would be left out.`}
                </Text>
                {copySwitch}
              </Stack>
            </Alert>
          );
        })()}
      </Paper>

      {/* Above the studio's own toolbar (10001) and the modal's floating
          buttons; the folder browser it opens goes above this in turn. */}
      <Modal
        opened={closePromptOpen}
        onClose={() => !promptSaving && setClosePromptOpen(false)}
        title="Save operations.json before closing"
        centered
        zIndex={10010}
        closeOnClickOutside={!promptSaving}
      >
        <Stack gap="sm">
          <Text size="sm">
            Your preprocessing operations haven't been saved to a file yet. Choose or type a folder
            on <b>{system || "—"}</b> to save <Code>operations.json</Code> in.
          </Text>
          <TapisPathField
            label="Folder"
            system={system}
            showSystemSelect={false}
            selectType="dir"
            path={promptDir}
            placeholder="/path/to/folder"
            onPathChange={(p) => { setPromptDir(p); setPromptError(null); }}
            browserZIndex={10020}
          />
          {promptTarget && (
            <Text size="xs" c="dimmed" style={{ overflowWrap: "anywhere" }}>
              Will write: {promptTarget}
            </Text>
          )}
          {promptError && (
            <Alert color="red" variant="light" icon={<IconAlertTriangle size={16} />} py={6}>
              <Text size="xs" style={{ wordBreak: "break-word" }}>{promptError}</Text>
            </Alert>
          )}
          <Group justify="space-between" mt="xs">
            <Button
              variant="subtle"
              color="gray"
              size="xs"
              disabled={promptSaving}
              onClick={() => { setClosePromptOpen(false); persistAndClose(); }}
            >
              Close without saving the file
            </Button>
            <Group gap="xs">
              <Button variant="default" disabled={promptSaving} onClick={() => setClosePromptOpen(false)}>
                Back to studio
              </Button>
              <Button loading={promptSaving} disabled={!promptTarget} onClick={saveFromPrompt}>
                Save and close
              </Button>
            </Group>
          </Group>
        </Stack>
      </Modal>

      <TapisDirectoryBrowser
        opened={browserOpen}
        system={system}
        rootPath={sourceDir}
        onPick={finishPick}
        onCancel={cancelPick}
      />
    </div>
  );
}

// The playground renders its own full-height AppShell, so give it the whole
// screen (see StepSettingsModal, which honors this).
(ImagePreprocessStudioPanel as any).fullScreen = true;
