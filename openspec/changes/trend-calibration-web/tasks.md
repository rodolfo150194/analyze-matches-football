# Tasks: Web Trigger for Trend Calibration Backtest

## Phase 1 — Backend model + command

- [x] 1.1 Add `params = models.JSONField(default=dict)` to `ImportJob` (`models.py`) + migration `0036_importjob_params.py`.
- [x] 1.2 Create `management/commands/run_trend_calibration.py`: `--job-id`; mark running/started_at; `LogCapturingStringIO`; read `job.params`; build `backtest_trends` kwargs (dates required, competitions/markets/levels/threshold/min_events/min_matches optional, persist→`persist+confirm`); single phase `update_progress(50, 'Ejecutando backtest_trends…')` → 100; check `cancel_requested` before the phase; completed/cancelled/failed + `error_message`; never raise.
- [x] 1.3 Command tests in `predictions/tests.py` (mock `call_command` inside the module): happy path wires dates/options and completes 100%; persist gating passes `persist+confirm`; persist=False omits them; cancel-before-phase → `cancelled` + not called; missing dates → `failed` + error; unknown job raises.

## Phase 2 — Backend API

- [x] 2.1 `CalibrationJobSerializer` in `api/serializers.py` (fields: id, status, created_at, started_at, completed_at, competitions, seasons, params, progress_percentage, current_step, cancel_requested, error_message, logs; read-only).
- [x] 2.2 `TrendCalibrationViewSet` in `api/views.py`: `permission_classes=[IsAuthenticated]`; `start` action (validate dates → 400; 409 if `params__kind='trend_calibration'` pending/running; create job with `created_by`; spawn `run_calibration_worker` thread); `retrieve`; `cancel` action; `latest` action (newest calibration job or null). Module fn `run_calibration_worker(job_id)` → `call_command('run_trend_calibration', job_id=...)`.
- [x] 2.3 Register `trend-calibration` in `api/urls.py`.
- [x] 2.4 API tests in `api/tests.py`: 401 anonymous start; 201 authenticated start creates job + mock worker; 400 bad dates; 409 when active job exists; retrieve 200/404; cancel sets flag; latest returns newest/null.

## Phase 3 — Frontend module

- [x] 3.1 `api/client.ts`: attach `X-Session-Token` header when `getSessionToken()` present (GET + POST), preserving no-token call shapes.
- [x] 3.2 `features/calibracion/types.ts` (CalibrationJob, StartParams) + `api.ts` (start/get/cancel/latest + hooks: `useCalibrationJobQuery` with `refetchInterval` 2s while pending/running, mutations seed cache).
- [x] 3.3 `features/calibracion/CalibracionPage.tsx`: login gate via `useSessionQuery`; form (start/end date, competitions, markets, persist checkbox); on submit → start → poll job; progress bar + current_step + logs (auto-scroll) + cancel; on mount `latest` re-attaches a running job; terminal states.
- [x] 3.4 Route `/calibracion` in `app/routes.tsx`; header "Calibración" button in `AppHeader.tsx` shown only when `user` present.

## Phase 4 — Frontend tests + validation

- [x] 4.1 Tests: `client.test.ts` (token header), `CalibracionPage.test.tsx` (login gate, form submit → apiPost, job progress/cancel, latest re-attach), `AppHeader.test.tsx` (link visible logged-in, absent logged-out), `routes.test.tsx` (wiring).
- [x] 4.2 Run backend `python manage.py test predictions`, frontend `npm run lint`, `npm run test`, `npm run build`.
