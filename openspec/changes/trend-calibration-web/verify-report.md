# Verify Report: Web Trigger for Trend Calibration Backtest

**Status:** ✅ Verified — new functionality green; builds pass; only pre-existing failures remain.

## Requirements coverage

| Requirement (proposal/design) | Status | Evidence |
| --- | --- | --- |
| Authenticated web trigger (never anonymous) | ✅ | `TrendCalibrationViewSet.permission_classes = [IsAuthenticated]`; test `test_start_requires_authentication` asserts 403 + no job created |
| Job carries calibration args | ✅ | `ImportJob.params` JSONField (migration 0036) holds dates/competitions/markets/persist |
| Runs `backtest_trends` unchanged | ✅ | `run_trend_calibration` wraps it via `call_command`; persist gates `--persist --confirm` |
| Live progress + logs | ✅ | `LogCapturingStringIO` reuse; page polls every 2s while pending/running |
| Cancellable | ✅ | `POST .../cancel/` sets `cancel_requested`; command stops before the phase |
| Re-attach across reloads | ✅ | `GET .../latest/` returns `{job}` envelope; page adopts a pending/running latest job |
| Start validation (dates, concurrency) | ✅ | 400 on missing/bad dates; 409 when a pending/running calibration job exists |
| Frontend auth-gated UI | ✅ | `/calibracion` route + header "Calibración" shown only when logged in; page gates on session |

## Backend verification

- `python manage.py test predictions.tests.RunTrendCalibrationCommandTest predictions.api.tests.TrendCalibrationApiTests` → **13 passed**:
  - Command: happy path wires dates/options + `persist`+`confirm`, report-only when persist=false, cancel-before-phase → `cancelled`, missing dates → `failed`, unknown job raises.
  - API: 403 anonymous, 201 + mock worker creates job with `created_by`, 400 bad dates, 409 active job, retrieve 200/404, cancel flag, latest newest-or-null.
- `makemigrations --check` clean; migration 0036 applied to the dev DB.
- Full suite `python manage.py test predictions` → **659 passed, 1 pre-existing failure**:
  - `RunFullSyncCommandTest.test_log_capture_survives_db_lock_and_keeps_lines` fails identically in a clean `HEAD` worktree (verified) — a pre-existing timing-sensitive test from the earlier `data-sync-button` change, unrelated to this feature.

## Frontend verification

- `vitest run src/features/calibracion src/api/client.test.ts src/components/AppHeader.test.tsx src/app/routes.test.tsx` → **34 passed** (page login-gate/loading/submit/optional-fields/persist-toggle/re-attach/cancel/failed/start-error; token header attach/no-attach; header link visibility + navigation; route wiring).
- Full suite `vitest run` → **467 passed, 1 pre-existing failure** (`EquipoPage.test.tsx` "renders last and next match cards" — already documented as pre-existing in the `data-sync-button` verify-report; not touched by this change).
- `npm run lint` → **0 errors** (pre-existing pattern warnings only).
- `npm run build` (`tsc -b && vite build`) → **OK**.

## Code review notes

- Auth denial returns 403 (not 401) because allauth's `XSessionTokenAuthentication` emits no `WWW-Authenticate` header — asserted with a comment.
- `latest` returns a `{job: null}` envelope, not a bare `Response(None)`, which otherwise produces a body-less response that breaks client parsing.
- `latest` orders by `-created_at, -id` for a deterministic tiebreak.
- `apiPost` merges `X-Session-Token` without disturbing existing header shapes (tests confirm).

## Notes / deviations from proposal

- Endpoint paths: `/api/trend-calibration/start/`, `/api/trend-calibration/{id}/`, `/api/trend-calibration/{id}/cancel/`, `/api/trend-calibration/latest/` (router-generated).
- `latest` returns `{job}` envelope (design said bare job/null).
- Backend edits applied via a temporary script because the session's edit tools couldn't reach `backend/` paths; script removed after apply.
