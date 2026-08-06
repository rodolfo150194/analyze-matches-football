# Proposal: Web Trigger for Trend Calibration Backtest

## Problem

The trend/counter-trend calibration (`backtest_trends --persist --confirm`, branch
`feat/tendencias-contratendencia`) only runs via terminal. Operators need SSH + venv +
a multi-flag command, and the report output stays invisible inside the app. Meanwhile
the app already has an authenticated session layer (django-allauth headless) and a
canonical tracked-background-job pattern (`ImportJob` + `LogCapturingStringIO` +
`run_full_sync`), which the previous sync button used — and which was later removed
because it was **unauthenticated** (`d92ef26`).

## Goal

An authenticated web page that runs the calibration backtest as a tracked background
job, streams progress + logs live, can be cancelled, and re-attaches to a running job
across reloads. The `--persist --confirm` write path (TrendCalibrationParams upsert) is
an explicit checkbox — never implied.

## Scope

- Backend: `params` JSONField on `ImportJob` (migration) so the job carries calibration
  arguments (dates, competitions, markets, persist flag).
- Backend: new `run_trend_calibration` management command (reuses `LogCapturingStringIO`,
  calls `backtest_trends` via `call_command`), mirrors `run_full_sync` status/progress/cancel.
- Backend: authenticated API — `POST /api/trend-calibration/start/`,
  `GET /api/trend-calibration/{id}/`, `POST /api/trend-calibration/{id}/cancel/`,
  `GET /api/trend-calibration/latest/` — `IsAuthenticated` only (never anonymous).
- Frontend: `features/calibracion/` module (types/api/page), route `/calibracion`, header
  link shown only when logged in; `api/client.ts` attaches `X-Session-Token` when present.
- Tests: backend command + API tests (401/409/201/404, cancel, latest), frontend page/header/client tests.

## Non-Goals

- No replacing the terminal for batch/report-only runs (web flow always runs the full
  backtest; `--json` report view is out of scope).
- No Docker scheduler integration, no scheduling, no RBAC beyond "any authenticated user".
- No new job model — `ImportJob` already tracks status/logs/progress/cancel.

## Risks / Rollback

- Risk: a long backtest holding the dev-server thread pool. Mitigation: daemon thread
  spawned by the start view (same as `run_sync_worker`); endpoint returns immediately.
- Risk: a job failing mid-run. Mitigation: `failed` status + `error_message` + logs
  surfaced in the page; start button recovers.
- Rollback: remove the frontend route/module + header link; endpoints/command are
  additive and harmless if left (auth-guarded).
