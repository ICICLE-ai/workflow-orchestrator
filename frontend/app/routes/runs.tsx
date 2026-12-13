import type { Route } from "./+types/runs";
import { AppShell, Container, Title, Text, Button, Group, Card, ThemeIcon, ActionIcon, Badge, Stack, Collapse, Loader, Modal, Code, ScrollArea, TextInput, Select, Tooltip } from "@mantine/core";
import { IconActivity, IconArrowLeft, IconRefresh, IconChevronDown, IconChevronRight, IconPlayerStop, IconFileText, IconSearch, IconPlayerPlay, IconUpload, IconServer } from "@tabler/icons-react";
import { notifications } from "@mantine/notifications";
import { useNavigate } from "react-router";
import { useState, useEffect, useCallback, useMemo, useRef } from "react";
import { apiFetch } from "../lib/api";
import TopNav from "../components/TopNav";
import ThemeToggle from "../components/ThemeToggle";
import ImportRunModal from "../components/ImportRunModal";

export async function clientLoader() {
  const res = await apiFetch("/api/pipeline-runs");
  if (!res.ok) throw new Error("Failed to load runs");
  return res.json();
}

const runColor = (s: string) => {
  const v = (s || "").toUpperCase();
  if (v === "COMPLETED") return "teal";
  if (v === "FAILED") return "red";
  if (v === "RUNNING") return "blue";
  if (v === "CANCELLED") return "orange";
  return "gray";
};
const stepColor = (s: string) => {
  if (s === "completed") return "teal";
  if (s === "running") return "blue";
  if (s === "failed") return "red";
  if (s === "blocked") return "yellow";
  if (s === "cancelled") return "orange";
  return "gray";
};

const STATUS_OPTIONS = ["RUNNING", "COMPLETED", "FAILED", "CANCELLED"];
const SORT_OPTIONS = [
  { value: "created_desc", label: "Newest first" },
  { value: "created_asc", label: "Oldest first" },
  { value: "name_asc", label: "Name (A–Z)" },
  { value: "name_desc", label: "Name (Z–A)" },
];

// How often an open logs view re-reads a step that's still running.
const LIVE_LOGS_MS = 5000;

// Modal that fetches and shows a step's failure detail: our recorded error,
// Tapis' outcome summary, and the container's stdout/stderr (tapisjob.out).
// `config` (the step's resolved inputs, passed down from the run detail
// already in hand) renders immediately — it doesn't wait on the logs fetch.
// While the step's job is active (the backend's `live`), it re-reads every
// LIVE_LOGS_MS without blanking, following the end of the output unless the
// user has scrolled up to read something.
export function StepLogsModal({ runId, nodeId, stepType, config, opened, onClose }:
  { runId: number; nodeId: number | null; stepType?: string; config?: any; opened: boolean; onClose: () => void }) {
  const [logs, setLogs] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const [updatedAt, setUpdatedAt] = useState<Date | null>(null);
  const outputRef = useRef<HTMLDivElement>(null);
  const followRef = useRef(true);

  const fetchLogs = useCallback(() =>
    apiFetch(`/api/pipeline-runs/${runId}/step/${nodeId}/logs`)
      .then((r) => r.ok ? r.json() : null)
      .catch(() => null), [runId, nodeId]);

  useEffect(() => {
    if (!opened || nodeId == null) return;
    setLoading(true); setLogs(null); followRef.current = true;
    fetchLogs()
      .then((d) => { setLogs(d); setUpdatedAt(new Date()); })
      .finally(() => setLoading(false));
  }, [opened, nodeId, fetchLogs]);

  const live = opened && Boolean(logs?.live);
  useEffect(() => {
    if (!live) return;
    const id = setInterval(() => {
      // A failed refresh keeps what's on screen rather than blanking it.
      fetchLogs().then((d) => { if (d) { setLogs(d); setUpdatedAt(new Date()); } });
    }, LIVE_LOGS_MS);
    return () => clearInterval(id);
  }, [live, fetchLogs]);

  useEffect(() => {
    const el = outputRef.current;
    if (el && followRef.current) el.scrollTop = el.scrollHeight;
  }, [logs?.job_output]);

  // While the step is still going, re-read its log so the output grows in
  // place. Keeps the last good copy on a failed refresh.
  const stillRunning = opened && nodeId != null && ["pending", "running"].includes(logs?.status);
  useEffect(() => {
    if (!stillRunning) return;
    const id = setInterval(() => {
      apiFetch(`/api/pipeline-runs/${runId}/step/${nodeId}/logs`)
        .then((r) => r.ok ? r.json() : null)
        .then((d) => { if (d) setLogs(d); })
        .catch(() => {});
    }, 5000);
    return () => clearInterval(id);
  }, [stillRunning, runId, nodeId]);

  return (
    <Modal opened={opened} onClose={onClose} size="xl" title={`Logs — ${stepType || 'step'} #${nodeId}`}>
      {config && Object.keys(config).length > 0 && (
        <div style={{ marginBottom: 16 }}>
          <Text size="sm" fw={600} mb={4}>Resolved configuration</Text>
          <Code block style={{ whiteSpace: 'pre-wrap', fontSize: 11 }}>{JSON.stringify(config, null, 2)}</Code>
        </div>
      )}
      {loading && <Loader />}
      {!loading && logs && (
        <Stack gap="sm">
          <Group gap="xs">
            <Badge color="gray" variant="light">step: {logs.status}</Badge>
            {logs.tapis_job_status && <Badge color="gray" variant="dot">tapis: {logs.tapis_job_status}</Badge>}
            {logs.tapis_job_uuid && <Text size="xs" c="dimmed">job {logs.tapis_job_uuid}</Text>}
            {logs.live && (
              <Badge color="blue" variant="light" leftSection={<Loader size={8} color="blue" />}>
                Live{updatedAt ? ` · updated ${updatedAt.toLocaleTimeString()}` : ''}
              </Badge>
            )}
          </Group>

          {logs.tapis_last_message && (
            <div>
              <Text size="sm" fw={600}>Tapis outcome</Text>
              <Code block style={{ whiteSpace: 'pre-wrap' }}>{logs.tapis_last_message}</Code>
            </div>
          )}

          {logs.error_message && (
            <div>
              <Text size="sm" fw={600}>Orchestrator error</Text>
              <Code block color="red" style={{ whiteSpace: 'pre-wrap' }}>{logs.error_message}</Code>
            </div>
          )}

          {logs.job_output && (
            <div>
              <Text size="sm" fw={600}>Container output ({logs.job_output_source || 'tapisjob.out'}, tail)</Text>
              <ScrollArea.Autosize
                mah={360}
                viewportRef={outputRef}
                onScrollPositionChange={() => {
                  const el = outputRef.current;
                  if (el) followRef.current = el.scrollHeight - el.scrollTop - el.clientHeight < 24;
                }}
              >
                <Code block style={{ fontSize: 11, whiteSpace: 'pre-wrap' }}>{logs.job_output}</Code>
              </ScrollArea.Autosize>
            </div>
          )}

          {logs.logs_note && <Text size="sm" c="dimmed">{logs.logs_note}</Text>}
          {!logs.tapis_last_message && !logs.error_message && !logs.job_output && !logs.logs_note && (
            <Text size="sm" c="dimmed">No logs available for this step.</Text>
          )}
        </Stack>
      )}
      {!loading && !logs && <Text c="dimmed">Could not load logs.</Text>}
    </Modal>
  );
}

function RunDetail({ runId }: { runId: number }) {
  const [detail, setDetail] = useState<any>(null);
  const [logStep, setLogStep] = useState<{ nodeId: number; stepType: string; config?: any } | null>(null);

  const load = useCallback(async () => {
    try {
      const r = await apiFetch(`/api/pipeline-runs/${runId}/detail`);
      if (r.ok) setDetail(await r.json());
    } catch { /* ignore */ }
  }, [runId]);

  useEffect(() => {
    load();
    // Auto-refresh while the run is active so nodes update live.
    const id = setInterval(load, 2500);
    return () => clearInterval(id);
  }, [load]);

  if (!detail) return <Loader size="sm" my="sm" />;
  // An imported run's job steps have their runner.log instead of a Tapis job.
  const isLocal = detail.frozen_config?.source === "local";

  return (
    <Stack gap={6} mt="sm">
      {(detail.steps || []).map((s: any) => (
        <Group key={s.node_id} justify="space-between" wrap="nowrap"
          style={{ borderBottom: '1px solid #f1f5f9', paddingBottom: 4 }}>
          <div style={{ minWidth: 0 }}>
            <Text size="sm" fw={500}>{s.step_type} <Text span size="xs" c="dimmed">#{s.node_id}</Text></Text>
            {s.error_message && <Text size="xs" c="red" lineClamp={2}>{s.error_message}</Text>}
          </div>
          <Group gap={6} wrap="nowrap">
            {(s.status === 'failed' || s.tapis_job_uuid || (isLocal && s.status !== 'pending')) && (
              <Button size="compact-xs" variant="subtle" color="gray"
                leftSection={<IconFileText size={12} />}
                onClick={() => setLogStep({ nodeId: s.node_id, stepType: s.step_type, config: s.config })}>
                Logs
              </Button>
            )}
            {s.tapis_job_status && <Badge size="xs" variant="dot" color="gray">{s.tapis_job_status}</Badge>}
            <Badge size="sm" color={stepColor(s.status)} variant="light">{s.status}</Badge>
          </Group>
        </Group>
      ))}
      {(!detail.steps || detail.steps.length === 0) && <Text size="xs" c="dimmed">No steps recorded.</Text>}
      <StepLogsModal
        runId={runId}
        nodeId={logStep?.nodeId ?? null}
        stepType={logStep?.stepType}
        config={logStep?.config}
        opened={logStep != null}
        onClose={() => setLogStep(null)}
      />
    </Stack>
  );
}

export default function Runs({ loaderData }: Route.ComponentProps) {
  const navigate = useNavigate();
  const [runs, setRuns] = useState<any[]>(loaderData || []);
  const [expanded, setExpanded] = useState<number | null>(null);
  const [refreshing, setRefreshing] = useState(false);

  const [stopping, setStopping] = useState<number | null>(null);
  const [resuming, setResuming] = useState<number | null>(null);
  const [importing, setImporting] = useState(false);

  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState<string | null>(null);
  const [sortBy, setSortBy] = useState<string>("created_desc");

  const visibleRuns = useMemo(() => {
    const q = search.trim().toLowerCase();
    let result = runs.filter((r: any) => {
      if (statusFilter && (r.status || "").toUpperCase() !== statusFilter) return false;
      if (!q) return true;
      const name = r.template_name || r.name || "";
      return name.toLowerCase().includes(q) || String(r.run_id).includes(q);
    });
    result = [...result].sort((a: any, b: any) => {
      switch (sortBy) {
        case "name_asc": return (a.template_name || a.name || "").localeCompare(b.template_name || b.name || "");
        case "name_desc": return (b.template_name || b.name || "").localeCompare(a.template_name || a.name || "");
        case "created_asc": return new Date(a.created_at || 0).getTime() - new Date(b.created_at || 0).getTime();
        case "created_desc":
        default: return new Date(b.created_at || 0).getTime() - new Date(a.created_at || 0).getTime();
      }
    });
    return result;
  }, [runs, search, statusFilter, sortBy]);

  const refresh = useCallback(async () => {
    setRefreshing(true);
    try {
      const r = await apiFetch("/api/pipeline-runs");
      if (r.ok) setRuns(await r.json());
    } catch { /* ignore */ }
    setRefreshing(false);
  }, []);

  // A run executed on the user's own node, from the run-<id>-report.zip the
  // runner writes at the end (see ImportRunModal and backend/engine/local_import.py).
  const handleImported = useCallback((result: { run_id: number; already_imported: boolean; paths_updated?: number }) => {
    setImporting(false);
    if (result.already_imported) {
      notifications.show({
        color: "blue",
        title: "Already imported",
        message: result.paths_updated
          ? `This package is run #${result.run_id}; its node outputs now open from the chosen Tapis system.`
          : `This package is run #${result.run_id}.`,
      });
    }
    navigate(`/runs/${result.run_id}`);
  }, [navigate]);

  // One-click "carry on from where it stopped" — no checkpoint, so nothing that
  // already succeeded is redone. Choosing a checkpoint (and changing a step's
  // config along with it) needs the graph for context, so that lives on the run
  // page's Resume modal rather than here.
  const handleResume = useCallback(async (runId: number) => {
    setResuming(runId);
    try {
      const r = await apiFetch(`/api/pipeline-runs/${runId}/resume`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: "{}",
      });
      if (!r.ok) {
        const err = await r.json().catch(() => ({}));
        throw new Error(err.detail || `Could not resume the run (HTTP ${r.status}).`);
      }
      const result = await r.json();
      notifications.show({
        color: "blue",
        title: `Run #${runId} resumed`,
        message: `${result.steps_rerunning.length} step(s) re-running, `
          + `${result.steps_preserved.length} preserved.`,
      });
    } catch (e: any) {
      notifications.show({
        color: "red",
        title: "Could not resume",
        message: e?.message || "Unknown error",
      });
    }
    setResuming(null);
    refresh();
  }, [refresh]);

  const handleStop = useCallback(async (runId: number) => {
    if (!window.confirm(`Stop run #${runId}? This cancels the workflow and any running Tapis job. This cannot be undone.`)) return;
    setStopping(runId);
    try {
      await apiFetch(`/api/pipeline-runs/${runId}/stop`, { method: "POST" });
    } catch { /* ignore */ }
    setStopping(null);
    refresh();
  }, [refresh]);

  // Auto-refresh the run list while any run is active.
  useEffect(() => {
    const anyActive = runs.some((r) => (r.status || "").toUpperCase() === "RUNNING");
    if (!anyActive) return;
    const id = setInterval(refresh, 3000);
    return () => clearInterval(id);
  }, [runs, refresh]);

  return (
    <AppShell header={{ height: 60 }} padding="md">
      <AppShell.Header>
        <Group h="100%" px="md" justify="space-between">
          {/* nowrap: the product name is long enough to wrap onto a second
              line on a narrow viewport, which a fixed 60px header would clip. */}
          <Group wrap="nowrap">
            <ActionIcon variant="subtle" color="gray" onClick={() => navigate('/')}>
              <IconArrowLeft size={20} />
            </ActionIcon>
            <ThemeIcon variant="gradient" gradient={{ from: 'indigo', to: 'cyan' }} size="md" radius="md">
              <IconActivity size={16} />
            </ThemeIcon>
            <Text fw={700} style={{ whiteSpace: 'nowrap' }}>No-Code Workflow Studio</Text>
            <TopNav />
          </Group>
          <ThemeToggle />
        </Group>
      </AppShell.Header>

      <AppShell.Main>
        <Container size="lg" py="xl">
          <Group justify="space-between" mb="xl">
            <Title order={2}>Past Runs</Title>
            <Group gap="sm">
              <Tooltip label="Import the run-<id>-report.zip the runner wrote after running this workflow on your own node">
                <Button variant="default" onClick={() => setImporting(true)} leftSection={<IconUpload size={16} />}>
                  Import local run
                </Button>
              </Tooltip>
              <ImportRunModal opened={importing} onClose={() => setImporting(false)} onImported={handleImported} />
              <Button variant="light" leftSection={refreshing ? <Loader size={14} /> : <IconRefresh size={16} />} onClick={refresh}>
                Refresh
              </Button>
            </Group>
          </Group>

          {runs.length === 0 ? (
            <Text c="dimmed" ta="center" py="xl">No runs yet. Execute a workflow to see it here.</Text>
          ) : (
            <>
              <Group mb="lg" gap="sm" wrap="wrap">
                <TextInput
                  placeholder="Search runs..."
                  leftSection={<IconSearch size={16} />}
                  value={search}
                  onChange={(e) => setSearch(e.currentTarget.value)}
                  style={{ flex: 1, minWidth: 200 }}
                />
                <Select
                  placeholder="All statuses"
                  data={STATUS_OPTIONS}
                  value={statusFilter}
                  onChange={setStatusFilter}
                  clearable
                  w={160}
                />
                <Select
                  data={SORT_OPTIONS}
                  value={sortBy}
                  onChange={(v) => setSortBy(v || "created_desc")}
                  allowDeselect={false}
                  w={170}
                />
              </Group>

              {visibleRuns.length === 0 ? (
                <Text c="dimmed" ta="center" py="xl">No runs match your filters.</Text>
              ) : (
                <Stack gap="sm">
                  {visibleRuns.map((r: any) => {
                const isRunning = (r.status || '').toUpperCase() === 'RUNNING';
                const isLocal = r.source === 'local';
                const canResume = !isLocal && ['FAILED', 'CANCELLED'].includes((r.status || '').toUpperCase());
                return (
                <Card key={r.run_id} shadow="sm" padding="md" radius="md" withBorder
                  style={isRunning ? { borderColor: '#3b82f6' } : undefined}>
                  <Group justify="space-between" wrap="nowrap">
                    <Group gap="sm" wrap="nowrap" style={{ cursor: 'pointer', flex: 1 }}
                      onClick={() => isRunning
                        ? navigate(`/runs/${r.run_id}`)
                        : setExpanded(expanded === r.run_id ? null : r.run_id)}>
                      {!isRunning && (expanded === r.run_id ? <IconChevronDown size={16} /> : <IconChevronRight size={16} />)}
                      <div>
                        <Text fw={600}>{r.template_name || r.name || `Run ${r.run_id}`}</Text>
                        <Text size="xs" c="dimmed">
                          run #{r.run_id}
                          {r.created_at ? ` · ${new Date(r.created_at).toLocaleString()}` : ''}
                          {isLocal ? ` · ran on ${r.host || 'your node'}` : ''}
                        </Text>
                      </div>
                    </Group>
                    <Group gap="sm" wrap="nowrap">
                      {isRunning && (
                        <Button size="xs" color="red" variant="light"
                          leftSection={stopping === r.run_id ? <Loader size={12} color="red" /> : <IconPlayerStop size={14} />}
                          disabled={stopping === r.run_id}
                          onClick={() => handleStop(r.run_id)}>
                          {stopping === r.run_id ? 'Stopping…' : 'Stop'}
                        </Button>
                      )}
                      {canResume && (
                        <Tooltip label="Carry on from where it stopped, keeping completed steps">
                          <Button size="xs" color="blue" variant="light"
                            leftSection={resuming === r.run_id ? <Loader size={12} /> : <IconPlayerPlay size={14} />}
                            disabled={resuming === r.run_id}
                            onClick={() => handleResume(r.run_id)}>
                            {resuming === r.run_id ? 'Resuming…' : 'Resume'}
                          </Button>
                        </Tooltip>
                      )}
                      <Button size="xs" variant={isRunning ? 'filled' : 'light'}
                        color={isRunning ? 'blue' : 'gray'}
                        onClick={() => navigate(`/runs/${r.run_id}`)}>
                        {isRunning ? 'View Live Graph' : 'View Graph'}
                      </Button>
                      {isLocal && (
                        <Tooltip label="Ran on your own node with the runner, then imported">
                          <Badge color="grape" variant="light" size="lg" leftSection={<IconServer size={12} />}>local</Badge>
                        </Tooltip>
                      )}
                      <Badge color={runColor(r.status)} variant="light" size="lg">{r.status}</Badge>
                    </Group>
                  </Group>
                  {!isRunning && (
                    <Collapse expanded={expanded === r.run_id}>
                      {expanded === r.run_id && <RunDetail runId={r.run_id} />}
                    </Collapse>
                  )}
                </Card>
                    );
                  })}
                </Stack>
              )}
            </>
          )}
        </Container>
      </AppShell.Main>
    </AppShell>
  );
}
