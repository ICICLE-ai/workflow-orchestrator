# No-Code Workflow Studio

A browser-based workflow builder for the full ML lifecycle: wire up a pipeline in
a drag-and-drop canvas — data sources, pre-processing, annotation, training,
inference, visualization, sinks — then execute it as a graph of real Tapis jobs
on HPC, and watch every step's status, config and logs live on the same canvas.

**Tags:** CI4AI, Digital-Agriculture, Software

### License

[![License](https://img.shields.io/badge/License-BSD_3--Clause-blue.svg)](https://opensource.org/licenses/BSD-3-Clause)
<!-- Add any other licenses you want to include. -->

## References

- [Tapis Jobs API](https://tapis-project.github.io/live-docs/?service=Jobs) — the HPC job submission service each step is submitted to.
- [README.md](README.md) — install and run the frontend + backend locally.
- [backend/INTEGRATION.md](backend/INTEGRATION.md) — Tapis credentials, app/system provisioning, and what the engine needs before a job can run.
- [docs/adding-a-step-form.md](docs/adding-a-step-form.md) — add a new step whose settings UI is auto-generated from its schema.
- [docs/adding-a-step-custom-ui.md](docs/adding-a-step-custom-ui.md) — add a step with a custom interactive panel (map, labeler, live preview).
- [frontend/app/pages/README.md](frontend/app/pages/README.md) — the step settings page contract (`StepPanelProps`).
- [docs/local-deployment.md](docs/local-deployment.md) — technical details of running a workflow on your own machine.
- [CHANGELOG.md](CHANGELOG.md) — what's new.

## Acknowledgements

<!-- Please include other funding sources above this line. -->

*National Science Foundation (NSF) funded AI institute for Intelligent Cyberinfrastructure with Computational Learning in the Environment (ICICLE) (OAC 2112606)*

## Issue reporting

Please report issues via [GitHub Issues](https://github.com/ICICLE-ai/workflow-orchestrator/issues).

---

# Tutorials

## Build a workflow (canvas)

Open the app (locally, `http://localhost:5173` — see [README.md](README.md)).
The dashboard is the entry point: **Manage Templates** and **Past Runs**, with a
persistent *Templates* / *Runs* nav in the header and a ⚙ **Secrets** menu on
the right.

<img width="1917" height="1024" alt="Screenshot 2026-08-14 201354" src="https://github.com/user-attachments/assets/9ad74ca7-89ba-48ba-9886-e400dfc4d01e" />

Sign in first — the widget in the bottom-left corner shows your Tapis username,
or a **Login with Tapis** button if you aren't signed in yet. Nothing that
touches files or submits jobs works until you are (see
[Sign in to Tapis](#sign-in-to-tapis)).

1. **Create a template** — go to **Templates → Create New Template**. You land on
   an empty canvas with the step palette down the right-hand side.

   <img width="1919" height="1022" alt="Screenshot 2026-08-14 175050" src="https://github.com/user-attachments/assets/ca623631-9345-4e66-87d0-da70112da25d" />

2. **Add steps** — the palette groups every registered step into collapsible
   sections: **Data Sources** (green, dashed), the eight pipeline stages —
   *Data Collection, Data Creation, Data Pre-processing, Data Harmonization,
   Training, Inference, Visualization, Post-processing* (blue), and **Data
   Sinks** (amber, dashed). Drag a card onto the canvas to add it as a node.

   <img width="1919" height="1027" alt="Screenshot 2026-08-14 175711" src="https://github.com/user-attachments/assets/36b93d04-ebeb-4c9a-a738-a9720892a4ed" />

3. **Understand a node** — each node shows its display name, its **inputs** on
   the left (teal handles) and **outputs** on the right (violet handles), with a
   badge naming each port's data type. The header carries three actions:

   | Icon | Action |
   | --- | --- |
   | ⚙ (blue) | **Settings** — the step's own configuration (see step 5). |
   | 🖥 (purple) | **Run Configuration** — the compute this step requests. Hidden for design-time-only steps. |
   | 🗑 (red) | **Delete** the node and every edge attached to it. |

   <img width="1919" height="1028" alt="Screenshot 2026-08-14 175537" src="https://github.com/user-attachments/assets/ebea11ba-d984-4866-b054-aa6a8763f534" />

4. **Connect steps** — drag from an output handle to an input handle. Connections
   are **type-checked**: a link is only allowed when the source port's data type
   matches the target's, is a subtype of it, or the target declares a coercion
   from it. An incompatible drop is refused with a red *Invalid Connection*
   toast naming both ports and their types.

   <img width="1919" height="1017" alt="Screenshot 2026-08-14 175330" src="https://github.com/user-attachments/assets/866cc965-77b0-438a-8a46-e59f658dc41f" />

6. **Configure each step** — click ⚙ on a node. Most steps get a form generated
   straight from their schema (numbers, switches, dropdowns, text, a Tapis path
   picker, a secret selector). Steps with a richer UI — Smart Labeler, Zero-Shot
   Annotation, the Geospatial Map viewer, Flight Plan, Training, Visualization,
   PATRA publishing, the image pre-processing studio — open their own interactive
   panel instead, some of them full-screen. Press **Save Configuration** (or
   **Save & Close**) to write the values back onto the node.

   <img width="1919" height="1022" alt="Screenshot 2026-08-14 175807" src="https://github.com/user-attachments/assets/44895f1e-24f7-414c-a669-036aa73fef3b" />

7. **Set the compute (optional)** — click 🖥 on any step that submits a job to set
   node count, cores per node, memory, max runtime and GPUs. Leave *Execution
   system* empty to inherit the run's target; the badge in the corner tells you
   whether the step declares itself a **GPU step** or a **CPU step**. If you do
   pin a system, the queue dropdown loads that system's real queues and warns
   when a request exceeds the queue's limits.

   <img width="1903" height="1021" alt="Screenshot 2026-08-14 175952" src="https://github.com/user-attachments/assets/a40ef753-e9f9-426c-b2bc-16e84a8f879e" />

8. **Save the template** — click **Save Template**, give it a name, description
   and allocation account, then **Confirm Save**.

   - Saving is **blocked** while any required input port has no incoming edge;
     the drawer lists exactly which node is missing which input.
   - Saving **warns** (but lets you proceed with *Save Anyway*) when a node's
     output isn't wired to a sink — those results won't be written anywhere.

   <img width="1918" height="1026" alt="Screenshot 2026-08-14 200222" src="https://github.com/user-attachments/assets/ac2a3415-4d87-4b43-93e1-0f76409648cf" />


Reopening a template from **Templates → Edit Template** puts you back on the
canvas with its title showing `name vN`. Saving again creates a **new version**
rather than overwriting the old one, so earlier runs keep pointing at exactly the
graph they executed.

## Run the workflow on Tapis

### Sign in

Standalone, click **Login with Tapis** in the bottom-left widget: the backend
redirects you to your Tapis tenant, and back to the app with a session cookie.
Embedded inside TapisUI, the host already holds your token — you're signed in
automatically and the widget shows your username with no login/logout controls.

### Set your run defaults (once)

Before your first run, tell the Studio where you usually run. Click **Run
defaults** in the header of the dashboard or the Templates page.


| Field | What to enter |
| --- | --- |
| **System** | The Tapis system your jobs run on, e.g. `pitzer-tapis` or `aws-tapis`. Picking one fills in its usual queues. |
| **CPU queue** | The queue for steps with no GPU, e.g. `cpu-partition` on `aws-tapis`. |
| **GPU queue** | The queue for GPU steps (training, zero-shot annotation, …), e.g. `a10g-partition` on `aws-tapis`. |
| **Work dir** | Your base folder on that system. Jobs run under it, and outputs go to `…/wf_runs`. |
| **Containers dir** | The folder on that system that holds the step container images (`trainer.sif`, `inf.sif`, …). Jobs then use these images in place instead of downloading them each run. See [How inputs reach a job](#how-inputs-reach-a-job). |
| **File staging** | **Off** (default): inputs already on the system are mounted into the container instead of copied, which is faster but needs Apptainer/Singularity on the compute nodes. **On**: Tapis copies every input into the job. |

![Run defaults dialog](./docs/images/run_defaults_modal.png)

**Work dir** and **Containers dir** have a **Browse** button (or press **Enter**
in the box) that opens the Tapis file browser on the chosen system. It works the
same way as in the step settings: see [Point a step at files on
Tapis](#point-a-step-at-files-on-tapis).

Click **Save defaults**. From then on, these values are used everywhere a
system, queue or folder is filled in for you:

- the **Run workflow** drawer of every workflow,
- each step's 🖥 **Run Configuration**,
- the **System** box of every file or folder field (data sources, sinks,
  preprocessing, zero-shot annotation, …), so **Browse** opens on your system.

Your defaults never overwrite something you chose yourself. The order is:

1. A value saved on the step itself (or wired in from an upstream step).
2. The settings you last launched **this workflow** with. Launching a workflow
   with different settings keeps them for that workflow only.
3. Your **Run defaults**.
4. The Studio's built-in default (`expanse-tapis-static`).

Leave a field blank to use the built-in default for it. Saving updates any
dialog that's already open, with no reload.

### Configure the run

With a saved template open, click **Run Workflow** (green, top right). The **Run
workflow** drawer opens, with three numbered sections. They start from your
[run defaults](#set-your-run-defaults-once), or from the settings this workflow
was last launched with.

<img width="1907" height="1020" alt="Screenshot 2026-08-14 200409" src="https://github.com/user-attachments/assets/abba229d-68ff-4533-bb39-db70dbd9b496" />

![Run Workflow Drawer](./docs/images/run_workflow_drawer.png)

1. **Run type:** how the pipeline is sent to Tapis.
   - **One job per step** (default): each step gets exactly the resources it asks
     for. Best for mixed CPU/GPU pipelines and long steps.
   - **Single job**: the whole pipeline runs as one Tapis job, so there's one queue
     wait instead of many. Best for short pipelines. See [Run a whole pipeline as
     one Tapis job](#run-a-whole-pipeline-as-one-tapis-job).
2. **Where each step runs:** pick a system and queue for **CPU steps**, and for
   **GPU steps** if the canvas has any. Each card lists the steps it applies to,
   so Zero-Shot Annotation and Training can run on a GPU queue while Flight Plan
   and Geospatial run on a CPU queue **in the same run**. (In single-job mode this
   becomes **Where the job runs**.) A step's own Run Configuration overrides this.
3. **Charge account:** the allocation to charge, e.g. `PAS2699`. It's filled in
   from the template's allocation account.

Two optional sections sit below, closed by default:

- **Storage & archive:** where outputs are written (work dir, archive system,
  archive dir), and the **containers dir**. The defaults are usually right. Each
  folder has a **Browse** button, so you can pick it instead of typing it.

![Storage & archive section](./docs/images/run_drawer_storage.png)
- **Trigger with a webhook:** a URL that starts this workflow from outside the
  Studio. See [Trigger a workflow from outside
  (webhook)](#trigger-a-workflow-from-outside-webhook).

Field-by-field detail is in [Run settings reference](#run-settings-reference).

### Verify before launching

At the bottom of the drawer there are two buttons:

- **Verify** checks the run on Tapis without launching anything.
- **Verify & launch** runs the same checks, then launches only if nothing would
  stop the run.

![Verification](./docs/images/verification.png)

The checks, grouped as they appear:

| Group | What's checked |
| --- | --- |
| **Settings** | Step settings the job itself would refuse, such as spray levels and starting values that don't match, a home position with only a latitude, or a malformed rate per level. Also warns about settings that run but are probably wrong. These checks don't need Tapis. |
| **Account** | Your Tapis login is accepted. |
| **Plan** | The workflow has steps that submit jobs; in single-job mode, that it can run as one job. |
| **Compute** | Each system is reachable, each queue exists, and every step's request (nodes, cores, memory, time) fits the queue's limits. |
| **Apps** | Each step's Tapis app is registered and visible to you. |
| **Data** | Each input path exists, and the output folder can be created. |

Each check shows ✓ passed, ⚠ warning or ✗ problem, with a short reason. Then:

- **All passed** or **only warnings:** the run launches (or is ready to).
- **A problem:** the run is not launched. Fix it, or press **Launch anyway** if
  you know better.
- **Changed a setting after verifying?** The result is marked *settings changed —
  re-verify*, and **Verify & launch** checks again before launching.

These are the mistakes that used to fail a run minutes in: an output folder you
can't write to, an app that isn't registered, a queue that doesn't exist, a
request over a queue's limits, or a missing input. Verifying catches them before
the run is created.

Good to know:

- Verifying creates the base output folder if it doesn't exist (the first thing
  any run would do there). It's the only reliable way to test that you can write
  to it.
- With **unsaved changes**, the checks use the last saved version, and you're
  asked to save before the run starts. Either way **what runs is what's on
  screen**: you can keep the edits as a new version, or run them without
  recording one.

### Watch it run

Launching takes you straight to `/runs/{id}`: the same graph, read-only, with
each node tinted by its live status.

<img width="1919" height="1015" alt="Screenshot 2026-08-14 200544" src="https://github.com/user-attachments/assets/ba14988f-5699-41c8-9733-169e40e17f42" />

| Node state | Meaning |
| --- | --- |
| **Pending** (grey, faded) | Not started. Shows *Waiting on: …* while an upstream step is unfinished. |
| **Running** (blue) | The step's Tapis job is in flight. |
| **Completed** (green) | Finished; its outgoing edges start animating. |
| **Failed** (red) | The step errored — open its logs. |
| **Blocked** / **Cancelled** | Upstream failure, or the run was stopped. |

A second, smaller badge carries the raw **Tapis job status** — the full
vocabulary (`STAGING_INPUTS`, `QUEUED`, `RUNNING`, `ARCHIVING`, `FINISHED`, …) —
so a step that looks stuck can be told apart from one merely sitting in a queue.
With **File staging** off (the default), `STAGING_INPUTS` is usually brief: inputs already on
the job's filesystem are mounted, not copied (see [How inputs reach a
job](#how-inputs-reach-a-job)).
The page polls every 2.5 s while the run is `RUNNING`; ⟳ in the header refreshes
on demand.

**Click any node** to open its logs: the step's resolved configuration, Tapis'
own outcome message, the orchestrator's error (if any), and the tail of the
container's `tapisjob.out`. Nodes that never submit a job (Smart Labeler, the
map viewer, …) open their own panel read-only against the run's resolved values
instead, so you can inspect what they produced.

<img width="1919" height="1025" alt="Screenshot 2026-08-14 200742" src="https://github.com/user-attachments/assets/e74402c1-d15e-43d7-82e7-694df2a15d1e" />

The ⚙ in the header shows the run's frozen launch configuration; **Edit Template**
jumps back to the canvas. A run that isn't in flight gets a **Resume** button —
carry on from where it stopped, or redo a chosen step and everything after it —
and a `FAILED` or `CANCELLED` one also gets **Start over**, which relaunches it
from the beginning as a new run with the same settings. See
[Stop, resume, and recover](#stop-resume-and-recover).

**Past Runs** (`/runs`) lists every run with its status, with a search box and
filters for status and ordering. Expand a finished run for its per-step
breakdown and logs, hit **View Live Graph** on an active one, **Stop** it — which
cancels the workflow and any in-flight Tapis job — or **Resume** a stopped or
failed one straight from the list.

<img width="1919" height="1019" alt="Screenshot 2026-08-14 200941" src="https://github.com/user-attachments/assets/faf7c864-693f-4d05-9289-4fadf44886f8" />

## Run the workflow on your own machine

Instead of submitting jobs to Tapis, you can run a saved workflow on a machine you
choose: an HPC node, a lab GPU box, or your own computer. You download one zip,
copy a few commands, and the workflow runs there. Nothing on that machine talks
back to the platform while it runs.

Open a saved template and click **Deploy to my node** (top right of the canvas).

![Deploy to my node button](./docs/images/users_node/deploy_button.png)

The dialog has three steps.

![Deploy to my node dialog](./docs/images/users_node/deploy_dialog.png)

### 1. Where will it run?

1. **Node:** pick the Tapis system your machine belongs to (e.g. `pitzer-tapis`).
   If it isn't on Tapis, pick **Other (my own machine)** and give it a name, like
   `lab-gpu-01`.

   ![Node picker](./docs/images/users_node/my_node_path_field.png)

2. **My data is at the same paths as on the platform:** leave this **on** when
   your machine can see the same folders the workflow uses, for example a node on
   the same cluster. Turn it off only if you've copied the data somewhere else;
   then choose that folder as the **Data root**.
3. **Work dir:** the folder where results are written. It's created if it doesn't
   exist.

Your choices are saved for this workflow (you'll see *Saved for this workflow ✓*),
so they're filled in next time, on any browser, and for new versions.

### 2. Check the workflow

A summary shows the number of steps, container images, credentials needed and
any warnings, with a **Ready to run** or **Needs attention** badge. Read any
warnings before continuing. Steps that only run inside the platform are listed
here, since they can't run on your machine.

### 3. Run it

Pick a tab and follow its numbered steps. Every command has a copy button.

| Tab | Use it when |
| --- | --- |
| **Apptainer** | Your machine has Apptainer, which most HPC clusters do. Recommended on HPC. |
| **Docker** | Your machine has Docker and allows privileged containers. |
| **Offline zip** | Your machine has no network access. Download the zip here and copy it over. |

Neither installed yet? Step 1 on the Docker and Apptainer tabs gives a command
to check, and **Not installed? How to install** shows the install commands for
your OS: Ubuntu, Debian, RHEL/Rocky/Alma, Fedora, macOS/Windows, an HPC
cluster's `module load`, or an Apptainer install that needs no root. The zip's
README has the same commands under "Before you start".

On the machine, the steps are the same for both Docker and Apptainer:

```bash
# 1. Download the zip (copy the exact command from the dialog)
curl -fL -o my-workflow-v3-deploy.zip '<link from the dialog>'

# 2. Unzip it and go into the folder
unzip my-workflow-v3-deploy.zip && cd my-workflow-v3

# 3. Run it. Apptainer route shown; the Docker tab gives its own command
./run.sh --data-root / --workdir /path/to/workdir --dry-run   # check first
./run.sh --data-root / --workdir /path/to/workdir             # then run
```

![Apptainer tab](./docs/images/users_node/apptainer_tab.png)

Tips:

- **Download links work for one hour.** If one has expired, copy a fresh one from
  the dialog.
- **Start with `--dry-run`.** It checks that every input is found and prints what
  each step would run, without running anything.
- **Changed a path after unzipping?** No need to download everything again. Use
  the dialog's *Changed the paths after unzipping?* box to replace just
  `bundle.json`, then run again.
- **Credentials:** if the workflow needs any (e.g. `HF_TOKEN`), the dialog shows
  an `export` step. They are never stored in the download.
- **Results** go into the work dir: one folder per step, a
  `run-<id>-report.json` summary, and `run-<id>-report.zip`, the package you
  import into the app (next section).

### See the run in the app

Every run, failed ones included, ends by writing `run-<id>-report.zip` to the
work dir. Import it to see the run in **Past Runs**, on its canvas, with each
step's status, log and results panels.

1. Open **Runs** and click **Import local run**.

   ![Import local run button on Past Runs](./docs/images/past_runs_import.png)

2. Choose where the zip is:
   - **From a Tapis path:** pick the Tapis system and give the zip's full path
     (it starts with `/`), or click **Browse**. Use this when the run was on an
     HPC node.
   - **Upload from this computer:** pick the zip from your computer. Use this
     when the node isn't on Tapis.
3. **Tapis system the node's files are on** (optional): large outputs, such as
   `output.gpkg`, stay on the node instead of going into the zip. Name the
   system here and the app opens them from there. From a Tapis path, it
   defaults to the zip's system.
4. Click **Import**.

   ![Import a run from your node dialog](./docs/images/import_run_dialog.png)

The run appears as an ordinary run of the template version you deployed,
marked **local** with the node's hostname. Importing the same zip again opens
the run it already created. An imported run can't be resumed or re-run from the
app, because its outputs are on your node: run it again there and import the
new zip. What the zip holds, and how to change its size limits, is in
[docs/local-deployment.md](./docs/local-deployment.md#viewing-the-run-on-the-platform).

---

# How-To Guides

## Sign in to Tapis

| Situation | What happens |
| --- | --- |
| Standalone app | **Login with Tapis** → OAuth2 redirect → session cookie. **Logout** clears it. |
| Embedded in TapisUI | The host's Tapis token is picked up automatically; no login/logout is offered. |
| Local dev, no Tapis client | Set `TAPIS_USE_MOCK=true` in `backend/.env` and `/login` gives you a mock session so the app stays runnable. |

Your token is what the engine submits jobs *as*, so runs are owned by, and
charged to, the person who launched them.

## Point a step at files on Tapis

Any path field rendered by the generic form (schema type `tapis_path`) gives you
a **system** dropdown plus a path box with a **Browse** button that opens the
Tapis file explorer scoped to the selected system. Pick a file or a directory
depending on what the field wants; the chosen system is stored alongside the
path, and downstream steps receive the full `tapis://system/path` URI rather than
a bare path.

Available systems: `pitzer-tapis`, `pitzer-tapis-static`, `cardinal-tapis`,
`ascend-tapis`, `expanse-tapis`, `expanse-tapis-static`, `aws-tapis`.
`pitzer-tapis-static` has two queues: `cpu` (its default) and `gpu`.

A field with no system chosen yet shows the system from your
[run defaults](#set-your-run-defaults-once). Once you pick a path, the system
shown is saved with it, so the step keeps pointing at the same place even if you
change your defaults later.

With **File staging** off (the default), inputs on the same filesystem as the step's job are
mounted into its container, not copied, so large image folders don't slow the
job's start. See [How inputs reach a job](#how-inputs-reach-a-job).

![Path field](./docs/images/path_field.png)

**Shortcuts**

| Where | Press | Does |
| --- | --- | --- |
| In a path box | **Enter** | Opens Browse at the typed path. |
| In the file browser | **Enter** | Selects the folder you're in (or the highlighted file, for a file field). |

If you Tab to a folder in the browser and press **Enter**, it opens that folder
instead, so keyboard navigation still works.

**Typos and missing folders.** If the typed path doesn't exist, Browse opens the
nearest folder that does and tells you so. When a folder name is close to one
that exists, it offers a fix, such as *Did you mean /fs/ess/PAS2699/agriculture?*
A path ending in `/` always opens that folder, even in a file field.

![Did you mean suggestion](./docs/images/path_did_you_mean.png)

**Folders in the run settings.** The same field, with **Browse**, **Enter** and
the *Did you mean* fix, is used for the folders you set when running:

| Where | Field | Browses on |
| --- | --- | --- |
| **Run workflow** drawer → Storage & archive | Work dir, Archive dir | The archive system |
| | Containers dir | The CPU steps' system (the GPU steps' system when every step needs a GPU) |
| 🖥 **Run Configuration** of a step | Job working directory | The system the step is pinned to (a plain, disabled box while it follows the run's target) |
| **Run defaults** | Work dir, Containers dir | The system chosen above them |

These fields have no system dropdown of their own: the system is the one shown
next to them. Whatever you pick is stored exactly as the browser shows it.

**Data that's only on your own machine.** Choose **My node (not on Tapis)** in the
system dropdown and type the path as it is on your machine. Browse is off for
these. A workflow using one can only run with
[Deploy to my node](#run-the-workflow-on-your-own-machine); launching it on Tapis
explains this instead of starting a run that can't reach your data.

## Find a template or run

Both lists have a search box, a filter and a sort order:

| List | Search by | Filter by | Sort by |
| --- | --- | --- | --- |
| **Templates** | name or description | category; All / Mine / Shared with me / Public | name (A–Z, Z–A), newest or oldest |
| **Past Runs** | workflow name or run number | status | newest or oldest, name (A–Z, Z–A) |

![Templates search, filter and sort](./docs/images/templates_search_filter.png)

## Duplicate or delete a template

Both are in the **⋯** menu on a template's card in the Templates list.

![Duplicate and Delete in the template menu](./docs/images/template_actions_menu.png)

- **Duplicate** works on any template you can see, including ones shared with
  you. Give the copy a name (it defaults to *name* (copy)) and click
  **Duplicate**. The copy is a new private template you own, made from the latest
  version with every step and setting. Runs and sharing are not copied.
- **Delete** appears only on templates you own. It deletes the template and all
  its versions, and can't be undone. If the template has runs, the dialog says
  how many and the button becomes **Delete template and N runs**. Those runs
  are deleted too, with their step history, logs and imported files. Outputs on
  Tapis storage are not touched.

## Share a workflow

A new workflow is **private**: only you can see it. To share it:

1. Save the workflow. Only a saved workflow can be shared.
2. Click **Share** in the canvas header, or the share icon on the workflow's card
   in the Templates list.

   ![Share button](./docs/images/share_button.png)

3. Choose who can see it:

   | Option | Who can see it |
   | --- | --- |
   | **Private** | Only you. |
   | **Specific people** | The groups and people you pick. |
   | **Public** | Every signed-in user. |

4. For **Specific people**, pick from **Groups** (only groups you belong to are
   listed) and add people by username under **People**. Remove someone with the
   ✕ on their name.
5. Click **Save**.

![Share dialog](./docs/images/share_dialog.png)

Good to know:

- **Every version is shared,** including the versions you save later. You don't
  need to share again after editing.
- **People appear in the picker once they've signed in** to the Studio at least
  once. Ask a colleague to sign in first if you can't find them.
- **Switching to Public keeps your list.** The groups and people you picked are
  kept, so switching back to **Specific people** restores them.
- **Only you can change the sharing.** People you share with can't re-share it.
- **To stop sharing,** open **Share** again and choose **Private**, or remove the
  person or group. They lose access straight away. Copies they already made stay
  theirs.

### What people you share with can do

| Action | Owner (you) | Shared with them / Public |
| --- | --- | --- |
| Open it and look at every step's settings | ✓ | ✓ |
| Run it | ✓ | ✓, as themselves |
| Set up a webhook for it | ✓ | ✓, their own webhook, firing as them |
| Save a new version | ✓ | ✗, they use **Save as my copy** |
| Change who it's shared with | ✓ | ✗ |
| See the other person's runs | ✗ | ✗ |

A run always belongs to the person who launched it. It uses **their** Tapis
login, **their** charge account and **their** [run
defaults](#set-your-run-defaults-once), and appears only in **their** *Past
Runs*. Sharing a workflow never shares your allocation or your runs.

### Use a workflow shared with you

Open **Templates** and filter by **Shared with me** (or **Public**). Each card
shows who shared it.

![Shared with me filter](./docs/images/templates_shared_with_me.png)

When you open it, a banner says it was shared with you and that you can view and
run it.


- **Run it as it is:** click **Run Workflow**. If you changed something on the
  canvas, you're asked to either **Run the published version as-is** (your
  changes are ignored) or cancel and make a copy.
- **Change it:** click **Save as my copy**. You get version 1 of a new workflow
  that you own, copied from the last saved version. Your copy starts **private**,
  whatever the original was, and later changes to the original don't affect it.

### Badges in the Templates list

| Badge | On | Means |
| --- | --- | --- |
| **Private** | Your workflow | Only you can see it. |
| **Shared** | Your workflow | Shared with specific people or groups. |
| **Public** | Any workflow | Every signed-in user can see it. |
| **Shared with you** | Someone else's | Someone shared it with you, or with a group you're in. Hover to see who. |

## Create a user group

Groups let you share with a whole team at once. Click **Groups** in the top
navigation, then **New Group**. You become the group's first admin.

![Groups page](./docs/images/groups_page.png)

- **Admins** can rename or delete the group, add and remove members, and make
  other members admins.
- **Members** can see who's in the group, share their own workflows with it,
  and leave it.

A group always keeps at least one admin, so the last admin has to promote
someone else before leaving. Deleting a group, or leaving it, removes access to
workflows that were shared only through that group.

## Switch between light and dark mode

Click the sun/moon icon in the header. Your choice applies everywhere in the
Studio, including the canvas and dialogs.

![Light/dark toggle](./docs/images/theme_toggle.png)

## Store an API token as a secret

Some steps need a credential (Weights & Biases, Hugging Face, …). Never type it
into a config field — put it in the vault instead:

1. Click the ⚙ **Secrets** icon on the dashboard header.
2. Enter a **key** (e.g. `WANDB_API_KEY`), the **value**, and an optional
   description, then **Add secret**.

<img width="1919" height="1025" alt="Screenshot 2026-08-14 201113" src="https://github.com/user-attachments/assets/5652e8d3-ee19-4e1d-8d9b-88988258d85a" />

Secrets are shared across your team and **write-only** — the list never returns a
value again. A step field of type `secret` then offers a dropdown of keys, and
only the *key* is stored on the node, in the saved template, and in the run's
frozen config. The real value is resolved server-side and substituted into the
job spec at submission time only.

Steps that always need one specific secret can reference it directly in their job
template as `${secrets.KEY}`, with no per-node field at all — see
[docs/adding-a-step-form.md](docs/adding-a-step-form.md).

## Send GPU and CPU steps to different systems

1. In the **Run workflow** drawer, set the **CPU steps** system and queue — every step
   with no GPU requirement follows it.
2. Set the **GPU steps** system and queue — every step whose definition declares
   `"resources": {"gpu": true}` follows this one instead. The card lists which
   steps on your canvas that currently applies to.
3. To take one specific node off both, open its 🖥 **Run Configuration** and pick
   an **Execution system** there. That pins the step to its own system and queue,
   ignoring the run's targets. Clearing it returns the step to inheriting.

Archiving stays run-level regardless: a run whose GPU steps are on Expanse and
CPU steps on OSC still writes all its artifacts to one place.

## Plan a precision spray mission

The spraying steps turn detections into a drone flight plan. A typical pipeline:

```
detections (JSON) + images ─► 🌐 Geospatial (GeoPackage) ─► 🚁 Flight Plan Generator ─► Mission Export Adapter
                                       │
                                       └─► 🗺️ Geospatial Map Viewer   (check the zones)
```

The work is split in two. The **GeoPackage step decides where to spray**: it
lays a grid over the field and gives every cell a **spray level**. The **Flight
Plan step decides how much**: it sets the rate for each level and plans the
flight.

### 1. Set the spray levels (GeoPackage step)

Under *When should a grid cell be sprayed?*:

- **Spray or don't**: a cell is sprayed (level `Yes`) or not (`No`).
- **Spray levels**: list levels from lowest to highest, e.g. `Low`,
  `Medium`, `High`, each with the value it **starts at**. A cell gets the
  highest level it reaches; below the first, it isn't sprayed (`No`).

The starting values are counted as **detections in the cell** (*Count
detections*), or as **% of the cell covered by weed** (*Measure weed area*). Weed area needs outlines
(segmentation polygons) in the results; with boxes only, the job stops, so use
*Count detections* instead. Starting values should increase from the first
level to the last; the form and the pre-launch check warn when they don't.

Leave **Don't cut the grid to the field** off unless you mean it. When it's on,
the grid covers a box around all detections, including ground between fields,
and the pre-launch check warns about it.

### 2. Set the rate per level (Flight Plan step)

The **Rate per spray level** table lists the levels of the GeoPackage step wired
into the Flight Plan step, with the value each one starts at. Enter a rate for
each:

| You enter | What happens |
| --- | --- |
| A rate, e.g. `5` | Cells at that level are sprayed at that rate. |
| Nothing | The level uses the **Dispersion rate** above. |
| `0` | The level isn't flown. |
| Nothing for any level | The whole plan uses the dispersion rate, as before. |

- **Rate unit:** `gal/acre` or `L/ha`. The total volume is reported in gallons
  or litres to match.
- **Deliver each level's rate by:**
  - **Ground speed** (default): the nozzles run at a fixed flow, and the drone
    flies slower where the rate is higher.
  - **Flow rate:** the drone flies at one speed, and the flow changes per level.
- **Minimum rate**, **Maximum speed** and **Maximum flow** are optional. The
  plan warns when a level's rate is below the minimum, or needs more speed or
  flow than the drone can deliver.

If you rename or remove a level in the GeoPackage step, the table shows rates
for levels that no longer exist, with a button to remove them. The pre-launch
check warns about the same mismatch. When the GeoPackage doesn't come straight
from a GeoPackage step, type the rates as `LEVEL=RATE` pairs instead, e.g.
`Low=1 Medium=3 High=5`.

### 3. Pick the home position

The home position is where the drone takes off and returns to refill. To find
it:

- **Search** for a place, road or address and press **Enter**, then pick a
  result. Search results come from OpenStreetMap.
- Or **paste coordinates**, e.g. `40.0130, -83.0430` or `40.0130° N, 83.0430° W`.
- **Go to field** zooms to the farm boundary; **My location** uses your
  browser's location, which is handy at the field.

The map opens in **Satellite** view, so you can see field edges, tracks and
roads. Click the exact spot, or drag the marker. Left unset, the drone starts
from the **field centre**. A home point more than 2 km from the field is flagged
in the form and in the plan's warnings.

### 4. Read the results

The Flight Plan step's log and `flight_plan.json` (`meta`) report:

- the **total spray volume**, the sum of rate × area over every sprayed cell;
- the **tank loads and refills** that volume needs;
- each level's rate, with the ground speed and flow that deliver it;
- **warnings**: levels with no rate, rates below the minimum, a far home point,
  and more.

The **Geospatial Map Viewer** shows the zones with a legend built from the
GeoPackage (each level and the value it starts at). Its colours stay distinct in
grayscale. It also has a scale bar, a north arrow, the grid's coordinate system
and cell size, and a swatch for every visible layer.

**Known limitation:** the Mission Export Adapter still flies the whole mission
at one cruise speed. With several rates and *Ground speed* control, the speeds
per level are in `flight_plan.json` but not in the exported mission files. Use
*Flow rate* control for graded rates until this is fixed.

### Optional: estimate the camera from the images

Some datasets don't record the camera's focal length or which way each image
points. The **📷 Camera Estimation** step measures both from the overlap between
consecutive images:

1. Wire a CSV Dataset (columns `filename`, `latitude`, `longitude`, `agl`) to
   its `metadata` input, and the images to `images`.
2. Wire its `camera_csv` output to the GeoPackage step's `metadata_csv` input.
3. In the GeoPackage step, set **geolocation** to `auto` or `ray`. The default
   footprint model doesn't use the estimated focal length.

It suits straight-down mapping flights over flat ground. See
[jobs/estimate_camera/README.md](jobs/estimate_camera/README.md).

## Run settings reference

| Section | Field | Meaning |
| --- | --- | --- |
| 1. Run type | **One job per step / Single job** | One Tapis job per step (default), or the whole pipeline as one job sized from the pipeline-wide maximum. See [Run a whole pipeline as one Tapis job](#run-a-whole-pipeline-as-one-tapis-job). |
| 2. Where each step runs | **CPU steps: System, Queue** | Where steps with no GPU requirement run. Queues are loaded live from the system, with each queue's limits shown. The system also becomes the default archive system. |
| | **GPU steps: System, Queue** | Where steps declaring a GPU requirement run. Only shown when the canvas has one. |
| 3. Charge account | **Charge account** | The allocation to charge (e.g. `PAS2699`). Prefilled from the template's allocation account. |
| Storage & archive | **Work dir** | Base dir on the system. Taken from your run defaults; otherwise derived from the CPU system, charge account and your Tapis username. Editable. |
| | **Archive system** | Where step outputs are archived, unless a sink node says otherwise. |
| | **Archive dir (optional)** | Base directory on the archive system. Blank derives it from *Work dir*. |
| | **Containers dir (optional)** | Folder on the exec system holding the step container images. A step that ships its image as an input uses the copy found here instead of downloading it each run. |
| | **File staging** | Off by default: same-filesystem inputs are mounted. Turn it on to have Tapis copy every input into the job. |

Work dir, Archive dir and Containers dir can be picked with **Browse**; see
[Folders in the run settings](#point-a-step-at-files-on-tapis).

Whatever you choose, each step archives under
`.../{run_id}/{step_type_key}/{node_id}`, so one run's artifacts never collide
with another's.

Every field starts from your [run defaults](#set-your-run-defaults-once). The
settings you launch with are remembered for this workflow, and used the next time
you open its drawer.

## Run a whole pipeline as one Tapis job

By default each step is its own Tapis job. That gets every step exactly the
resources it asks for and lets independent branches run at the same time — but it
also means a five-step workflow queues five times, and on a busy allocation the
queue wait is usually longer than the compute.

**Run workflow → Run type → Single job** submits the entire pipeline as ONE Tapis
job instead. The steps run one after another inside a single allocation, so there
is one queue wait for the whole workflow.

![Single job run type](./docs/images/single_job_panel.png)

### How the one job is sized

One job makes one resource request, so the per-step requests are merged into an
envelope that fits every step. The panel shows the arithmetic, and hovering a row
lists what each step asked for:

| Field | Merged by | Why |
| --- | --- | --- |
| Nodes, Cores / node, Memory | **max** across steps | The job has to be able to host the hungriest step. |
| GPUs | **max** across steps | As above — and only when a step actually wants one. |
| Max runtime | **sum** across steps | They run one after another in this one allocation. A wall clock of only the longest step would have the scheduler kill the job partway through the pipeline. |

Each number is taken from what the step would really have used on its own: the
node's own **Run Configuration** if it has one, otherwise the step's own job
definition. Sources, sinks and panel steps request no compute and are ignored.

### GPUs

GPU resources are requested **only when some step actually needs one**. A pipeline
whose steps are all CPU-only goes to the run's CPU target with no `-G` request at
all, so it is never queued behind GPU availability it has no use for. As soon as
one step declares a GPU requirement, the whole job goes to the run's **GPU** target
and asks for the largest GPU count any step wanted. The panel's badge says which
target was chosen, and names the steps responsible.

### What you give up

- **Concurrency.** Independent branches that would have overlapped now run in
  sequence. That is why runtime is summed.
- **Per-step checkpoints.** *Resume* on a single-job run re-runs the whole
  pipeline: the allocation it ran in is gone, so there is no mid-job state to pick
  up from. Resuming from a specific step is refused rather than silently ignored.
  Per-step mode still gives you checkpoints (see [Stop, resume, and recover](#stop-resume-and-recover)).
- **Per-step exec systems.** One job has one exec system, so a node pinned to its
  own is ignored — with a warning naming it.
- **Steps that run inside the platform.** A step like *Annotation Format Adapter*
  executes Python in the backend, not in a container, so there is nothing for the
  one job to run. Those pipelines are refused up front, naming the step, and
  **Verify & launch** is disabled rather than offering a run that would fail.

Everything else is unchanged: the same run page, the same per-step statuses and
artifact paths, the same archive layout. The job's own report is read back out of
the archive when it finishes, so a single job still fills in each step's outputs
individually instead of showing one opaque bar.

### Operator setup (required once)

This mode submits one job of a **`wf-runner`** Tapis app — the same runner that
powers *Deploy to my node*, registered as a ZIP-runtime app so it can invoke
`apptainer` per step on the compute node. Until that app exists in your tenant,
the panel will still show the merged job it *would* submit, but nothing can be
launched.

[`runner/tapis-app/README.md`](runner/tapis-app/README.md) has the app definition
and the registration steps. Two backend settings matter:

| Variable | Meaning |
| --- | --- |
| `WF_RUNNER_APP_ID` / `WF_RUNNER_APP_VERSION` | The registered app (defaults `wf-runner` / `1.0`). |
| `WF_RUNNER_IMAGES_DIR` | Directory on the exec system holding the step `.sif` images. Strongly recommended: without it, images with a known URL are staged into the job on every run, and a pipeline using an image with no known source is refused. |

## Trigger a workflow from outside (webhook)

A webhook is a secret URL that starts your workflow from outside the Studio: a
field sensor, a cron job on your own machine, or another pipeline can launch it
with no browser and no login.

1. Open a saved template and click **Run Workflow**.
2. Set up the run as usual (run type, where steps run, charge account).
3. Open **Trigger with a webhook** at the bottom of the drawer. The webhook is
   created the first time you open it.
4. Use **Copy URL** or **Copy curl**. Calling it starts a run:

```bash
curl -X POST "https://<backend>/api/webhooks/<token>"
```

![Webhook trigger](./docs/images/webhook_trigger.png)

The panel also shows how many runs the webhook has started, when it last fired,
a link to its last run, and which version a call would run.

What a call runs, and as whom:

- **Your run.** It fires as *you* — your Tapis token, your allocation, your entry
  in *Past Runs* — whoever calls the URL.
- **The latest saved version.** A webhook belongs to the workflow, not to the
  version you happened to create it on, so saving a new version changes what the
  URL runs. The panel names the version a call would execute. Drafts (from *run
  without saving*) are skipped.
- **The run settings in the drawer.** The webhook uses the run type, systems,
  queues, charge account and archive paths shown in the drawer. Change any of
  them and the webhook is updated automatically. If saving fails, the panel says
  so in red, shows the settings the webhook still uses, and offers to retry.
- **Nothing from the request.** Any JSON body you POST is read and discarded: an
  unauthenticated caller must not be able to redirect a charge account or an
  archive path.

The URL is the only credential involved, so treat it like a password:

| Control | Effect |
| --- | --- |
| **Enabled** switch | Turns the URL off and on. Copies already handed out work again once re-enabled. |
| **Regenerate** (↻) | Issues a new URL and kills the old one — what to press if a URL leaks. |
| **Delete** (🗑) | Removes the webhook. Runs it already started are untouched. |

Unknown, deleted and disabled tokens all answer `404 No such webhook`, with
nothing to tell them apart, so the endpoint can't be used to hunt for live URLs.
Two fires of the same webhook less than `WEBHOOK_MIN_INTERVAL_SECONDS` apart
(default 5) are refused with `429`, so a retry loop on the caller's end can't
spend an allocation queueing one run per request.

Backend configuration: set `WEBHOOK_BASE_URL` when the backend is reachable from
outside on a different host than `APP_BASE_URL` (a tunnel, a reverse proxy) — the
URL handed to the user is built from it.

A *trigger* is the entity behind all of this, and webhook is its first kind. The
API is shaped for the ones that follow (a schedule, a file arriving, an upstream
run finishing): they are new `trigger_type` values on
`POST /api/workflow-templates/{template_version_id}/triggers`, not new endpoints.
See `WorkflowTrigger` in `backend/models.py` for the model and its security
notes, and the `triggers` tag in [docs/openapi.yaml](docs/openapi.yaml) for the
full surface.

## Run configuration reference (per step)

| Field | Default | Meaning |
| --- | --- | --- |
| **Execution system** | Your run defaults' system, else `expanse-tapis-static` | Pin this step to its own system. Clear it to follow the run's CPU or GPU target. |
| **Queue** | Your default CPU or GPU queue, else `tapisShared` (GPU steps: `tapisGPUShared`) | Only selectable once a system is pinned. Picking `aws-tapis` selects `cpu-partition`, or `a10g-partition` for a GPU step. |
| **Job working directory** | Your run defaults' work dir, else the system's own | Where the job runs on that system. Each job gets its own subfolder. Once the step is pinned to a system, **Browse** picks the folder on it. |
| **Node count** | 1 | Nodes requested. |
| **Cores per node** | 8 | Cores per node requested. |
| **Memory (MB)** | 16000 | Memory requested. |
| **Max runtime (minutes)** | 45 | Wall-clock limit. |
| **GPUs** | 0 (GPU steps: 1) | Becomes a `-G <n>` scheduler request. `0` on a GPU step removes it. |

Defaults apply only to a step whose Run Configuration has never been saved. Once
you save it, the step keeps those values.

![Run Configuration dialog](./docs/images/run_configuration_modal.png)

These override whatever the step type's own job template specifies. When a queue
is pinned, over-requesting against its published limits is flagged here rather
than by a Tapis rejection minutes into the run.

## Fix a workflow that won't save

| Message | Fix |
| --- | --- |
| *"X" is missing required input "y"* | Connect that input to an upstream output or a data source. Optional inputs are never flagged. |
| *"X" output "y" is not saved to a sink* | Add a sink node (e.g. **💾 Write Results (JSON)**) and wire the output into it — or press **Save Anyway** if leaving it unconsumed is deliberate. |
| *Cannot connect: … is incompatible with …* | The two ports' data types don't match. Insert an adapter step, or use a port of the right type. |

## Stop, resume, and recover

- **Stop** a running run from the *Past Runs* list. This cancels the durable
  workflow, its child step workflows, and any in-flight Tapis job. Stopping is
  not the end of the run — a stopped run can be resumed.
- **Resume** picks the run back up without repeating work it already did. Steps
  that completed keep their outputs; only what never finished runs again. It's
  on the run's page, and on any `FAILED` or `CANCELLED` run in the *Past Runs*
  list for the one-click case.
- **Start over** appears on a `FAILED` or `CANCELLED` run's page and launches the
  same template version with the same Tapis options as a *separate* run, leaving
  this one's record intact — no re-entering settings.

### Resuming from a checkpoint

The run page's **Resume** button opens a picker with two kinds of choice:

- *Continue where it stopped* — every completed step is kept, and the steps that
  failed, were cancelled, or never started run again.
- *Redo `<step>` and everything after it* — re-runs that step even if it already
  succeeded, along with everything downstream of it, because redoing a step
  invalidates the inputs its dependents consumed. Steps upstream are untouched.

Either way the modal lists exactly which steps will re-run and which are
preserved before you commit.

When you name a step, you can also edit **that step's configuration** right in
the modal. The change applies to this resume only — the saved template is not
touched — which is the quick path for a run that broke on a bad parameter: fix
the value, resume from that step, and the hours of completed work before it are
not repeated. To change the workflow itself instead, use **Edit Template** on the
run page; it opens the exact version that ran, and saving creates a new version
to launch fresh.

Resuming continues the *same* run rather than creating a new one, so a run's
history stays one thread no matter how many attempts it took.

## Add or update a container image link (developers)

When a workflow runs on someone's own machine, each step's container image
(`.sif`) is downloaded from a link. All of these links are kept in one file:
**`backend/image_sources.json`**.

1. Create a download link for the image, e.g. a Tapis postit. Give it plenty of
   allowed uses and a long expiry, because every download uses one.
2. Add it to the `images` section. The key is the step's Tapis app id (or its
   step name); case and `-`/`_` don't matter:
   ```json
   "generate-flight-plan": "https://icicleai.tapis.io/v3/files/postits/redeem/…"
   ```
3. Check it:
   ```bash
   cd backend && uv run python scripts/check_image_sources.py
   ```
   It lists every step and its link, and flags keys that don't match a step.
4. Add the link's ID (the part after `/redeem/`) to the allowlist in
   `.gitleaks.toml`, next to the other image links. The PR's secret scan treats
   every Tapis postit link as a secret until it's listed there, so skipping
   this fails CI.

No restart is needed. From then on, any workflow using that step includes the
image in its deployment zip and shows the link in the Deploy dialog and the zip's
README.

For training, inference and preprocessing, a link here replaces the one in the
step's own `step.json` when deploying. Platform runs still use `step.json`, so
update both when the link changes.

## Build and publish the job images (developers)

Every job step runs in an Apptainer image (`.sif`) built from a `.def` file in
`jobs/<job>/`. When a job's script changes, rebuild its image, publish it, and
point the step's Tapis app at the new version.

**Build.** Builds need Linux with Apptainer, e.g. an HPC login node (add
`--fakeroot` when you can't build as root). Build from the job's own folder, as
some `.def` files copy files by relative path:

```bash
cd jobs/generate_geopackage
apptainer build --force generate_geopackage.sif generate_geopackage.def
```

**Publish to GHCR.** Apptainer pushes a SIF to the GitHub Container Registry as
an ORAS artifact; it stays a SIF and isn't converted to a Docker image. The
token needs the `write:packages` scope:

```bash
echo $GITHUB_TOKEN | apptainer registry login -u <github-user> --password-stdin oras://ghcr.io
apptainer push generate_geopackage.sif oras://ghcr.io/icicle-ai/generate-geopackage:1.0.0
```

To build and push every job image in one go, from the repo root:

```bash
VERSION=1.0.0
REG=oras://ghcr.io/icicle-ai

# folder:def file name:image name
for entry in \
  class_histogram:class_histogram:class-histogram \
  estimate_camera:estimate_camera:estimate-camera \
  extract_frames:extract_frames:extract-frames \
  flight_mission_adaptar:export_flight_mission:export-flight-mission \
  flight_plan_generator:generate_flight_plan:generate-flight-plan \
  generate_geopackage:generate_geopackage:generate-geopackage \
  hf_inference:infer_main:hf-inference \
  scouting_mission_generator:scouting_mission:scouting-mission \
  wf_utils:wf_utils:wf-utils \
  yolo_inference:yolo_infer:yolo-infer \
  zero_shot_annotation:zero_shot_annotation:zero-shot-annotation
do
  IFS=: read dir def name <<< "$entry"
  ( cd "jobs/$dir" \
    && apptainer build --force "$def.sif" "$def.def" \
    && apptainer push "$def.sif" "$REG/$name:$VERSION" ) \
    || echo "FAILED: $dir"
done
```

Pull one with `apptainer pull x.sif oras://ghcr.io/icicle-ai/<name>:<version>`
(`oras://`, not `docker://`).

Good to know:

- A new GHCR package is **private**. Make it public (Package settings → Change
  visibility) or link it to this repository; otherwise every machine has to log
  in before it can pull.
- A SIF is pushed as one layer, and GHCR limits a layer to 10 GB.
- Push a **new tag** when an image changes rather than overwriting one, so
  earlier runs stay reproducible.
- **Where the images are used from:**
  - A Tapis app's container image is set where the app is registered, outside
    this repository. Test one app with an `oras://` image before switching the
    rest.
  - Steps that download their image as a job input (training, inference,
    preprocessing) and [`backend/image_sources.json`](#add-or-update-a-container-image-link-developers)
    need plain HTTPS links. Tapis can't stage an `oras://` reference, so for
    those, pull the images into the run's **Containers dir** instead.

The workflow runner image (`ghcr.io/icicle-ai/workflow-runner`) only needs
rebuilding when `runner/wf_runner/` changes; see [docs/local-deployment.md](docs/local-deployment.md).

## Add a new step type

Steps are registered from `backend/steps/<key>/step.json` — no frontend code is
needed for a step whose settings are ordinary fields.

- Form-rendered settings: [docs/adding-a-step-form.md](docs/adding-a-step-form.md)
- Custom interactive panel: [docs/adding-a-step-custom-ui.md](docs/adding-a-step-custom-ui.md)

---

# Explanation

## Templates, versions, and runs

A **template** is a named graph: nodes (a step type + its configuration) and
edges (output port → input port). Saving an existing template writes a **new
version** instead of mutating it, and a run always points at one specific
version. Launching with unsaved edits still records the exact graph behind the
scenes — as a version if you asked for one, otherwise as a hidden draft — so
every run stays reproducible and none of them silently changes meaning when you
edit the template later.

A **run** additionally freezes its launch configuration (exec systems, queues,
account, directories, and the resolved node/edge snapshot). That frozen config is
what the engine reads when rendering each step's job, and what the run page's ⚙
drawer shows you afterwards.

## Ports and type compatibility

Every port has a data type — `image_dir`, `pytorch_model`, `json_results`,
`csv_data`, `shapefile`, `geopackage`, `heatmap_image`, and others. An edge is
allowed when:

1. the types are identical, or
2. the source type is a **subtype** of the target type (e.g. `image_dir` into a
   port accepting `file_collection`), or
3. the target type declares a **coercion** from the source type.

This is checked in the browser as you draw the connection, and again on the
server when the template is saved. It is what makes a graph structurally valid
before a single job is submitted.

## The step catalogue

| Stage | Steps |
| --- | --- |
| **Data Sources** | Image Directory, YOLO Labels Directory, CSV Dataset, JSON File, Pretrained Model, Shapefile, GeoPackage |
| **Data Collection** | Extract Frames |
| **Data Pre-processing** | Preprocessing, Image Crop, Image pre-processing studio |
| **Training** | Model Training, Publish to PATRA |
| **Inference** | Model Inference, YOLO Inference, Object Detection, Image Classifier, Zero-Shot Annotation, Few-Shot Annotation, Smart Labeler |
| **Visualization** | Visualization, Heatmap Generation, Class Histogram, Geospatial Map Viewer |
| **Post-processing** | Geospatial (GeoPackage), Camera Estimation, Custom Shapefile, Flight Plan Generator, Mission Export Adapter, Annotation Format Adapter |
| **Data Sinks** | Write Image Directory, Write Model, Write Results (JSON), Write CSV, Write Shapefile, Write Heatmap |

Sources have outputs but no inputs; sinks have inputs but no outputs. Empty
stages still appear in the palette so the pipeline's shape stays visible.

## Design-time steps vs job steps

Most steps submit a Tapis job. A few — Smart Labeler, the Geospatial Map viewer,
the Annotation Format Adapter's editor — are **design-time only**: they run
entirely in the browser against Tapis files, produce their output there and then,
and never queue anything. Those nodes have no 🖥 Run Configuration icon (there's
no compute to request), and on a run page clicking one opens its panel rather
than a log view.

## How inputs reach a job

Tapis normally **copies** every input into a job's folder before the job starts.
For a large image folder that copy can take longer than the job itself, even when
the data already sits on the machine the job runs on.

**File staging** (in [Run defaults](#set-your-run-defaults-once), or under
**Storage & archive** in the Run workflow drawer) decides what happens:

- **Off (default):** the Studio only copies when it has to, as shown below. This
  needs Apptainer/Singularity on the compute nodes, as on the OSC systems.
- **On:** every input is copied by Tapis. This works on any system. Turn it on if
  a step can't see its input inside the job. A container image found in your
  **Containers dir** is copied from there instead of being downloaded from its
  link.

```mermaid
flowchart TD
    A[Step input<br/>tapis://system/path] --> B{Same filesystem<br/>as the job's system?}
    B -- No --> C[Copied in by Tapis<br/>STAGING_INPUTS]
    B -- Yes --> D{Container image<br/>.sif input?}
    D -- No --> F[Mounted read-only<br/>into the container]
    D -- Yes --> C
```


- **Same filesystem.** An input on the job's own system is mounted read-only
  into the container (`--bind host-path:container-path:ro`). The OSC systems
  `pitzer-tapis`, `pitzer-tapis-static`, `cardinal-tapis` and `ascend-tapis` share `/fs/ess` and
  `/fs/scratch`, so data on any of them is mounted on the others too.
- **Different filesystem.** Data on another site, or behind an `https://` link,
  is still copied in as before.
- **Container images.** Training, inference and preprocessing ship their
  container as a `.sif` input. The container runs from that file, so it is
  always copied into the job. If your **Containers dir** has a file with the same
  name (case, `-` and `_` ignored), it's copied from there instead of being
  downloaded from its link.
- **When in doubt, copy.** If the Studio can't confirm a mount will work (a
  Docker-based app, a missing source, a Tapis error), the input is copied as
  before. Mounting never makes a job fail.

Mounting works with Apptainer/Singularity apps only. A step author can keep an
input copied by adding `"bind": false` to it in the step's `step.json`, for a tool
that writes into its own input folder.

**Keep outputs with a sink.** Jobs no longer archive their outputs to a second
location. Each job runs inside its run's folder, and its outputs stay there,
where the next step reads them:

```
<work dir>/wf_runs/<run_id>/<step_type>/<node_id>/<job id>/
    output/  tapisjob.out  tapisjob.sh  (inputs, when staged)
```

Every attempt at a step (a resume, a redo) gets its own `<job id>` folder. Scratch space is purged on a schedule, so **wire any output
you want to keep into a sink node** (e.g. **💾 Write Results (JSON)**). An app
whose own Tapis definition sets an archive system still archives there.

## From node to Tapis job

When a run executes, the engine walks the DAG in dependency order. For each node
it resolves the node's inputs from its incoming edges (binding the upstream
step's output URIs to this step's input ports), merges the node's frozen
configuration, resolves any secret references, renders the step type's Tapis job
template by substituting `${…}` placeholders, mounts the inputs it can (see
[How inputs reach a job](#how-inputs-reach-a-job)), and submits it to
`POST /v3/jobs/submit`. It then polls the job's status until it finishes,
recording each transition against the step — which is exactly what the canvas is
showing you live. Per-step state lives in `pipeline_run` / `run_step`; if no
Tapis credential is configured the engine falls back to a mock client so the
system still runs end-to-end locally.

Full detail, including credentials and the provisioning a real run requires, is
in [backend/INTEGRATION.md](backend/INTEGRATION.md).
