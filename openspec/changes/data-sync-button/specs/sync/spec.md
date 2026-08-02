# Delta Spec: Data Sync Button with Floating Progress Console

Domain: `sync`

## ADDED Requirements

### Requirement: Start full sync job
The system SHALL expose `POST /api/sync/start/` that creates an `ImportJob`
(seasons resolved from `settings.SYNC_SEASON` with current-year fallback,
competitions defaulting to empty) and spawns a daemon thread running the
`run_full_sync` command for that job id. The endpoint SHALL return the created
job payload with `201 Created` immediately, without blocking on the job.

### Requirement: Poll sync job status
The system SHALL expose `GET /api/sync/{id}/` returning `id`, `status`,
`progress_percentage`, `current_step`, `logs` (full text), `error_message`,
`cancel_requested`, and timestamps. Unknown ids SHALL return `404`.

### Requirement: Cancel sync job
The system SHALL expose `POST /api/sync/{id}/cancel/` that sets
`cancel_requested=True` on a running/pending job and returns the updated job.
Cancelling a terminal job is a no-op.

### Requirement: No overlapping jobs
`POST /api/sync/start/` SHALL return `409 Conflict` with the existing job when
a pending/running job already exists (the API-Football quota is shared).

### Requirement: Full sync flow command
`python manage.py run_full_sync --job-id N` SHALL:
- mark the job `running` + `started_at`;
- run `sync_scheduled` for each resolved season of the job, then
  `complement_sofascore --seasons ...`, then `calculate_stats`;
- capture all stdout/stderr into the job logs (every 2s flush);
- update `progress_percentage`/`current_step` as phases complete;
- stop before the next phase when `cancel_requested` is set, marking `cancelled`;
- mark `completed` with 100% on success, `failed` with `error_message` on exception;
- never raise out of the command (a phase failure is logged and the flow continues).

### Requirement: Frontend sync module
The frontend SHALL provide a `features/sync/` module with:
- `api.ts` — `startSyncJob`, `getSyncJob`, `cancelSyncJob` using `apiClient`/`apiPost`;
- `SyncJobContext` — provider persisting the active job id in `localStorage`
  (key `onside-stats:sync:active-job`), re-attaching on reload, polling every 2s
  while `pending`/`running`, exposing `job`, `isRunning`, `startSync`, `cancelSync`, `dismissSync`;
- `SyncDock` — fixed bottom-right floating panel with a progress bar, status text,
  expand/collapse toggle, and a scrollable log view when expanded (auto-scroll to bottom);
- `SyncButton` — header button labeled "Sincronizar" disabled while running.

### Requirement: Header wiring
`AppHeader` SHALL render the `SyncButton`; `App` SHALL render the `SyncDock`
inside the provider. Existing header button ordering tests SHALL be updated.

### Scenario: Happy path
Given no active job, When the user clicks "Sincronizar", Then a job starts, the
dock appears bottom-right with progress %, and expanding shows live logs. When the
flow finishes, the dock shows 100% / "Completado" and stops polling.

### Scenario: Cancel mid-run
Given a running job, When the user clicks cancel in the dock, Then
`cancel_requested` is set, the command stops after the current phase, and the dock
shows "Cancelado".

### Scenario: Failed job
Given a job that throws (e.g. missing API key), When it completes, Then status is
`failed`, `error_message` is visible in the dock, and the button is enabled again
for retry.
