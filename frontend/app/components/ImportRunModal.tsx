import { useEffect, useState } from "react";
import { Modal, SegmentedControl, Stack, Text, Select, FileInput, Button, Group, Alert } from "@mantine/core";
import { IconUpload, IconServer } from "@tabler/icons-react";
import { apiFetch } from "../lib/api";
import { DEFAULT_TAPIS_SYSTEM, NODE_LOCAL_SYSTEM, TAPIS_SYSTEMS } from "../lib/tapis";
import TapisPathField from "./TapisPathField";

// Import a run executed on the user's own node from the runner's
// run-<id>-report.zip — read from a Tapis path, or uploaded from this computer
// (see backend/engine/local_import.py). "Node's files are on" lets outputs the
// runner left on the node (too large to pack, e.g. output.gpkg) open from that
// Tapis system.
export default function ImportRunModal({
  opened,
  onClose,
  onImported,
}: {
  opened: boolean;
  onClose: () => void;
  onImported: (result: { run_id: number; already_imported: boolean; paths_updated?: number }) => void;
}) {
  const [source, setSource] = useState<"tapis" | "upload">("tapis");
  const [system, setSystem] = useState(DEFAULT_TAPIS_SYSTEM);
  const [path, setPath] = useState("");
  const [file, setFile] = useState<File | null>(null);
  // null = follow the zip's system (Tapis import) / none (upload)
  const [nodeSystem, setNodeSystem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => { if (opened) setError(null); }, [opened]);

  const effectiveNodeSystem = nodeSystem ?? (source === "tapis" ? system : null);
  const pathOk = path.trim().startsWith("/") && path.trim().toLowerCase().endsWith(".zip");
  const canImport = source === "tapis"
    ? !!system && system !== NODE_LOCAL_SYSTEM && pathOk
    : !!file;

  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      const r = source === "tapis"
        ? await apiFetch("/api/pipeline-runs/import-tapis", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ system, path: path.trim(), node_system: effectiveNodeSystem }),
          })
        // The zip is sent as the raw body; the backend has no multipart parser.
        : await apiFetch(
            `/api/pipeline-runs/import-local${effectiveNodeSystem ? `?node_system=${encodeURIComponent(effectiveNodeSystem)}` : ""}`,
            { method: "POST", headers: { "Content-Type": "application/zip" }, body: file },
          );
      if (!r.ok) {
        const err = await r.json().catch(() => ({}));
        throw new Error(err.detail || `Could not import the run (HTTP ${r.status}).`);
      }
      onImported(await r.json());
    } catch (e: any) {
      setError(e?.message || "Unknown error");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal opened={opened} onClose={onClose} title="Import a run from your node" size="lg">
      <Stack gap="md">
        <Text size="sm" c="dimmed">
          Use the <code>run-&lt;id&gt;-report.zip</code> the runner writes at the end of a run.
        </Text>
        <SegmentedControl
          value={source}
          onChange={(v) => setSource(v as "tapis" | "upload")}
          data={[
            { value: "tapis", label: "From a Tapis path" },
            { value: "upload", label: "Upload from this computer" },
          ]}
        />

        {source === "tapis" ? (
          <TapisPathField
            label="Report zip"
            description="The system and full path of the zip, e.g. /fs/scratch/PAS…/run-20261203-005912-report.zip"
            system={system}
            path={path}
            selectType="file"
            onSystemChange={setSystem}
            onPathChange={setPath}
          />
        ) : (
          <FileInput
            label="Report zip"
            placeholder="Choose run-<id>-report.zip"
            accept=".zip,application/zip"
            value={file}
            onChange={setFile}
            leftSection={<IconUpload size={14} />}
            clearable
          />
        )}
        {source === "tapis" && system === NODE_LOCAL_SYSTEM && (
          <Text size="xs" c="red">Pick a Tapis system — use "Upload from this computer" for a zip that isn't on Tapis.</Text>
        )}
        {source === "tapis" && path.trim() && !pathOk && (
          <Text size="xs" c="red">Give the full path to the .zip file, starting with /.</Text>
        )}

        <Select
          label="Tapis system the node's files are on"
          description={
            source === "tapis"
              ? "Large outputs (like output.gpkg) stay on the node rather than in the zip; they're opened from this system. Defaults to the zip's system."
              : "Large outputs (like output.gpkg) stay on the node rather than in the zip. Pick the system that can read the node's paths to view them; leave empty if none can."
          }
          placeholder={source === "tapis" ? `Same as the zip (${system || "—"})` : "None"}
          data={TAPIS_SYSTEMS}
          value={nodeSystem}
          onChange={setNodeSystem}
          clearable
          leftSection={<IconServer size={14} />}
          comboboxProps={{ withinPortal: true }}
        />

        {error && <Alert color="red" variant="light">{error}</Alert>}

        <Group justify="flex-end">
          <Button variant="default" onClick={onClose} disabled={busy}>Cancel</Button>
          <Button onClick={submit} loading={busy} disabled={!canImport}>Import</Button>
        </Group>
      </Stack>
    </Modal>
  );
}
