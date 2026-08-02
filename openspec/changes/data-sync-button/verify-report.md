# Verify Report: Data Sync Button with Floating Progress Console

**Status:** ✅ Verified — all scenarios pass, builds green, reviews clean.

## Requirements coverage

| Requirement (proposal/design) | Status | Evidence |
| --- | --- | --- |
| Button in header starts the full update flow as a tracked job | ✅ | `SyncButton` in `AppHeader`; `POST /api/sync/start/` creates `ImportJob` and spawns `run_full_sync` in a daemon thread |
| Full flow = `sync_scheduled` per season → `complement_sofascore` → `calculate_stats` | ✅ | `run_full_sync.py` phases; seasons resolved from `job.seasons` CSV + current-year fallback (`_default_sync_seasons`) |
| Floating window bottom-right with progress bar | ✅ | `SyncDock` fixed bottom-right, percentage + animated bar, status label, current step |
| Expandable to detailed logs | ✅ | Logs from `LogCapturingStringIO` (capped at `MAX_LOG_LINES`), auto-expand on start, chevron collapse, auto-scroll, colored prefixes |
| Job survives refresh (persisted active job id) | ✅ | `SyncJobContext` persists id in localStorage, re-attaches on reload via polling |
| Cancellable | ✅ | `POST /api/sync/{id}/cancel/` sets `cancel_requested`; command stops between phases and keeps progress |
| Error surfacing | ✅ | Failed jobs show `status=failed` + `error_message` + logs in the dock; start button recovers |
| Concurrency guard | ✅ | `409 Conflict` when a pending/running job exists; frontend adopts the running job instead of erroring |
| Stale-job cleanup | ✅ | Persisted id is dropped only on a real 404; transient network errors keep the id for re-attach |

## Backend verification

- `python manage.py test predictions.api.tests.SyncJobApiTests predictions.tests.RunFullSyncCommandTest` → **12 passed** (start 201 + mock worker, retrieve payload/404, cancel flag, full-stack command run, cancel-before-first-phase → `cancelled`, empty-phases guard → `failed` with `error_message`).
- Full suite `python manage.py test predictions` (project venv, Python 3.13) → **541 passed**, no regressions.

## Frontend verification

- `npx vitest run src/features/sync src/api/client.test.ts src/components/AppHeader.test.tsx src/App.test.tsx` → **33 passed** (dock renders/expands/collapses, terminal states, `error_message`, 404 cleanup gated on real 404, network-error keeps persisted id, last-known-data snapshot preserved, 409 adoption, button disabled while running, `apiPost`).
- `npm run lint` → **0 errors** (pre-existing pattern warnings only).
- `npm run build` (`tsc -b && vite build`) → **OK**.

## Code review

- `code-reviewer-deepseek-flash` ran through multiple rounds; all flagged items fixed and re-reviewed:
  - URL mismatch `/sync/jobs/{id}/` → `/sync/{id}/` (frontend `api.ts` + spec/docs)
  - `percent` `NameError` on cancel-before-first-phase
  - Syntax errors in backend tests (CRLF escape issues)
  - Seasons CSV parsing + current-year inclusion
  - 409 concurrency guard + frontend adoption (`ApiError.body` + `isSyncJob`)
  - `aria-live` sr-only region (announces status/percent, not raw logs)
  - `MAX_LOG_LINES` cap on dock logs
  - Cancel keeps progress (no reset to 0)
  - `error_message` rendered in dock
  - `vi.importActual` mock pattern (avoids circular-mock TDZ)
  - 404-gated cleanup + last-known-data snapshot on transient errors
  - Deterministic test timing (`waitFor` on query state, cache seeded before mount)
- Final review: **no remaining issues**.

## Notes / deviations from proposal

- Endpoint paths are `/api/sync/start/`, `/api/sync/{id}/`, `/api/sync/{id}/cancel/` (the proposal wrote `/sync/jobs/<id>/`; the router generates `/sync/{id}/` — docs/spec updated to match the implemented route).
- `calculate_stats` was added to the flow (the proposal listed only `sync_scheduled` + `complement_sofascore`) so TeamStats regenerate after the sync; matches the worker script's intent of a complete update.
- Pre-existing uncommitted EquipoPage changes from another session cause 1 unrelated frontend test failure (`EquipoPage.test.tsx`, expects a "Partidos" heading); not touched by this change.
