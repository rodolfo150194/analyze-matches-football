# Design: Data Sync Button with Floating Progress Console

## ADR-1: Reuse ImportJob + LogCapturingStringIO instead of new infra

`ImportJob` already has status/logs/progress/cancel/error fields, and
`LogCapturingStringIO` already streams captured stdout to `job.logs` every 2s
via a daemon flush thread. The new `run_full_sync` command reuses both (importing
`LogCapturingStringIO` from `run_import_job.py`). No new models, no migration.
The existing `run_import_job` command stays untouched (it only covers
`import_sofascore_complete`).

## ADR-2: Background thread, not subprocess, not blocking request

The start view spawns `threading.Thread(target=run_sync_worker, args=(job_id,), daemon=True)`
so the endpoint returns immediately. `run_sync_worker` is a thin module-level
function that calls `call_command('run_full_sync', job_id=...)` — directly
testable and mockable in API tests. Matches the existing `run_import_job`
"run in background thread" intent (its docstring even says "use start_import_view()",
which never existed — this change finally wires the pattern).

## ADR-3: Flow = sync_scheduled (per season) → complement_sofascore → calculate_stats

Mirrors `sync_up_to_date_worker.ps1` (the canonical full flow). Seasons resolved
once at job creation (`settings.SYNC_SEASON` with current-year fallback) and stored
in `job.seasons` as CSV, so the command is self-contained. `sync_scheduled` itself
runs fixtures/detail/standings/odds/injuries + normalizers + trends. Phase count
drives `progress_percentage`; a phase failure is logged but does not abort the flow.

## ADR-4: Progress = phase index / phase count

Each phase (one `sync_scheduled` per season + `complement_sofascore` +
`calculate_stats`) is a discrete step. Progress updates via `job.update_progress()`
(atomic `.update()`). Current step text = human phase label. Cancel is checked
between phases only (a phase already running completes).

## ADR-5: Frontend = module-local context + polling

`SyncJobContext` holds the active job id (localStorage-persisted so a page reload
re-attaches), exposes the job via TanStack Query (`refetchInterval: 2000` while
pending/running, disabled otherwise). `SyncDock` is pure presentational — reads the
context, never fetches. Polling stops on terminal status; logs render from
`job.logs` with auto-scroll.

## Sequence (frontend)

```
[Click Sincronizar] → POST /api/sync/start/ → {job} → context saves id
→ useSyncJobQuery(id) polls GET /api/sync/jobs/{id}/ every 2s
→ SyncDock renders progress bar + (expanded) logs
→ [Cancelar] → POST /api/sync/jobs/{id}/cancel/ → command stops after phase
→ terminal status → polling stops → dock shows Completado/Fallido/Cancelado
```

## API surface

| Method | Path | Body | Returns |
|--------|------|------|---------|
| POST | /api/sync/start/ | — | SyncJob (201) or 409 when a pending/running job exists |
| GET | /api/sync/{id}/ | — | SyncJob or 404 |
| POST | /api/sync/{id}/cancel/ | — | SyncJob |

(URLs are the DRF router-generated shapes for the `sync` ViewSet — the earlier
`jobs/`-prefixed draft was dropped during apply.)

Serialized fields: id, status, created_at, started_at, completed_at, competitions,
seasons, progress_percentage, current_step, cancel_requested, error_message, logs.

## File changes

- `backend/predictions/management/commands/run_full_sync.py` (new)
- `backend/predictions/api/views.py` (add SyncViewSet + run_sync_worker)
- `backend/predictions/api/serializers.py` (add SyncJobSerializer)
- `backend/predictions/api/urls.py` (register `sync` router)
- `backend/predictions/api/tests.py` (endpoint + command tests)
- `frontend/src/api/client.ts` (apiPost helper)
- `frontend/src/features/sync/{api,types,SyncJobContext,SyncDock,SyncButton}.tsx`
- `frontend/src/components/AppHeader.tsx`, `frontend/src/App.tsx`
- `frontend/src/App.test.tsx`, `AppHeader.test.tsx` (header button updates)
- `frontend/src/index.css` (dock animations/tokens)

## Risks

- Dev server reload kills in-flight job threads → job stuck `running`. Mitigated:
  stale `running` jobs are surfaced by the dock; start view is a no-op if the
  active job is still `running` (frontend disables the button anyway).
- `complement_sofascore` needs Playwright/network — failure surfaces as `failed`
  with the error in logs; flow continues (phases independent).
