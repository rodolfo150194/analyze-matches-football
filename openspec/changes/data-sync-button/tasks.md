# Tasks: Data Sync Button with Floating Progress Console

## Phase 1 — Backend command

- [x] 1.1 Create `backend/predictions/management/commands/run_full_sync.py`:
      `--job-id` arg; reuse `LogCapturingStringIO` from `run_import_job.py`; mark
      job running/started_at; phases = `sync_scheduled` per season (from
      `job.seasons` CSV) → `complement_sofascore --seasons ...` → `calculate_stats`;
      capture stdout/stderr; update progress per phase; check `cancel_requested`
      between phases; complete/fail/cancel status; never raise.
- [x] 1.2 Tests for the command (in `predictions/tests.py`): happy path reaches
      `completed` 100%; a phase raising is logged and flow continues; cancel sets
      `cancelled`.

## Phase 2 — Backend API

- [x] 2.1 `SyncJobSerializer` in `predictions/api/serializers.py` (fields listed in design).
- [x] 2.2 `SyncViewSet` in `predictions/api/views.py` (start/retrieve/cancel actions)
      + `run_sync_worker(job_id)` module function using `call_command`.
- [x] 2.3 Register `sync` in `predictions/api/urls.py`.
- [x] 2.4 API tests in `predictions/api/tests.py`: start returns 201 + creates job
      (mock worker); retrieve returns payload/404; cancel sets flag; full-stack test
      with real command + in-memory DB (no network).

## Phase 3 — Frontend API + context

- [x] 3.1 `apiPost` helper in `frontend/src/api/client.ts` (+ test).
- [x] 3.2 `features/sync/types.ts` + `api.ts` (startSyncJob/getSyncJob/cancelSyncJob).
- [x] 3.3 `SyncJobContext.tsx` — provider, localStorage persistence, 2s polling via
      TanStack Query, `startSync/cancelSync/dismissSync`, `isRunning`.

## Phase 4 — Frontend UI

- [x] 4.1 `SyncButton.tsx` — header button "Sincronizar", disabled while running.
- [x] 4.2 `SyncDock.tsx` — fixed bottom-right; progress bar; status text;
      expand/collapse; logs with auto-scroll; cancel + close buttons.
- [x] 4.3 Wire `SyncButton` into `AppHeader`, `SyncJobProvider` + `SyncDock` into `App`.
- [x] 4.4 CSS: dock animations in `index.css` (respect reduced-motion).

## Phase 5 — Frontend tests + validation

- [x] 5.1 Unit tests: client `apiPost`; `SyncJobContext` (start/cancel/dismiss,
      polling); `SyncDock` (renders progress, expands logs, auto-scroll); `SyncButton`.
- [x] 5.2 Update `App.test.tsx` / `AppHeader.test.tsx` for the new header button.
- [x] 5.3 Run: `python manage.py test predictions` (backend), `npm run lint`,
      `npm run test`, `npm run build` (frontend).
