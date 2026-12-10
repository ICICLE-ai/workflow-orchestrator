import { useEffect, useState } from "react";
import { Modal, Stack, Text, TextInput, Button, Group, Alert } from "@mantine/core";
import { apiFetch } from "../lib/api";

// Duplicate: copies the template's latest version into a new template the
// caller owns (POST .../clone), under a name they choose.
export function DuplicateTemplateDialog({
  template,
  onClose,
  onDone,
}: {
  template: { template_version_id: number; name: string };
  onClose: () => void;
  onDone: (result: { template_version_id: number; name: string }) => void;
}) {
  const [name, setName] = useState(`${template.name} (copy)`);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      const r = await apiFetch(`/api/workflow-templates/${template.template_version_id}/clone`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: name.trim() }),
      });
      const body = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(body.detail || `Could not duplicate (HTTP ${r.status}).`);
      onDone(body);
    } catch (e: any) {
      setError(e?.message || "Unknown error");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal opened onClose={onClose} title="Duplicate template">
      <Stack gap="md">
        <Text size="sm" c="dimmed">
          Makes a private copy of the latest version, with every step and setting. Runs and sharing aren't copied.
        </Text>
        <TextInput
          label="Name of the copy"
          value={name}
          onChange={(e) => setName(e.currentTarget.value)}
          onKeyDown={(e) => { if (e.key === "Enter" && name.trim()) submit(); }}
          data-autofocus
        />
        {error && <Alert color="red" variant="light">{error}</Alert>}
        <Group justify="flex-end">
          <Button variant="default" onClick={onClose} disabled={busy}>Cancel</Button>
          <Button onClick={submit} loading={busy} disabled={!name.trim()}>Duplicate</Button>
        </Group>
      </Stack>
    </Modal>
  );
}

// Delete: every version of a template the caller owns. The backend refuses a
// template with runs unless delete_runs is set, so the first attempt finds out
// whether there are runs and the dialog then asks about them explicitly.
export function DeleteTemplateDialog({
  template,
  onClose,
  onDone,
}: {
  template: { template_id: number; name: string; version: number };
  onClose: () => void;
  onDone: (result: { runs_deleted: number }) => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [runCount, setRunCount] = useState<number | null>(null);

  useEffect(() => { setRunCount(null); setError(null); }, [template.template_id]);

  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      const qs = runCount ? "?delete_runs=true" : "";
      const r = await apiFetch(`/api/workflow-templates/${template.template_id}${qs}`, { method: "DELETE" });
      const body = await r.json().catch(() => ({}));
      if (r.status === 409 && body.detail?.needs_delete_runs) {
        setRunCount(body.detail.run_count);
        return;
      }
      if (!r.ok) {
        const d = body.detail;
        throw new Error((typeof d === "string" ? d : d?.message) || `Could not delete (HTTP ${r.status}).`);
      }
      onDone(body);
    } catch (e: any) {
      setError(e?.message || "Unknown error");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal opened onClose={onClose} title="Delete template">
      <Stack gap="md">
        <Text size="sm">
          Delete <b>{template.name}</b>
          {template.version > 1 ? ` and all ${template.version} of its versions` : ""}? This can't be undone.
        </Text>
        {runCount ? (
          <Alert color="red" variant="light" title={`It has ${runCount} run${runCount === 1 ? "" : "s"}`}>
            Deleting the template also deletes {runCount === 1 ? "that run" : `those ${runCount} runs`}, with their
            step history, logs and imported files. Outputs on Tapis storage are not touched.
          </Alert>
        ) : null}
        {error && <Alert color="red" variant="light">{error}</Alert>}
        <Group justify="flex-end">
          <Button variant="default" onClick={onClose} disabled={busy}>Cancel</Button>
          <Button color="red" onClick={submit} loading={busy}>
            {runCount ? `Delete template and ${runCount} run${runCount === 1 ? "" : "s"}` : "Delete"}
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}
