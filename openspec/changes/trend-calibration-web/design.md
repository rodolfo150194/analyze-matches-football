# Design: Web Trigger for Trend Calibration Backtest

## Technical Approach

Reuse the project's canonical tracked-job pipeline (proposal/design of `data-sync-button`):
`ImportJob` + `LogCapturingStringIO` + a `run_*` management command, wired to an
authenticated DRF ViewSet and a React page with 2s polling. The `backtest_trends`
command is invoked unchanged via `call_command`, so calibration logic stays in one place.

## Architecture Decisions

| Decision | Choice | Alternatives | Why |
|----------|--------|--------------|-----|
| Auth | `IsAuthenticated` on the whole ViewSet | AllowAny (as the removed sync) | The sync trigger was removed for being anonymous; this feature only exists for logged-in operators |
| Job carrier | `ImportJob` + new `params` JSONField | New model | One tracked-job table; `params` holds calibration args the fixed columns can't |
| Worker | `run_calibration_worker(job_id)` module fn in a daemon thread | Celery, subprocess | Matches `run_sync_worker`/`run_full_sync`; no infra added; endpoint returns immediately |
| Command | `run_trend_calibration` wraps `backtest_trends` | Duplicate backtest logic | `call_command` reuses thresholds/sweeps; logs captured via `LogCapturingStringIO` |
| Frontend | `features/calibracion/` page + header link (logged-in only) | Rebuild SyncDock | The sync dock was deleted; a plain page is simpler and auth-gated |
| Token | `api/client.ts` attaches `X-Session-Token` when present | Copy auth client per-call | One place to authenticate every POST/GET; harmless on public endpoints |

## Data Flow

```
[Page /calibracion] --POST /api/trend-calibration/start/ {dates, markets, persist}
   → ViewSet.start (validates, 409 if active job) → ImportJob(params JSON) created_by=user
   → threading.Thread(run_calibration_worker) ── call_command('run_trend_calibration')
        → backtest_trends (report; --persist --confirm only if persist=true)
        → LogCapturingStringIO → job.logs every 2s; progress 0→100
   → page polls GET /api/trend-calibration/{id}/ every 2s while pending/running
   → POST .../{id}/cancel/ sets cancel_requested; command stops before the phase
   → reload: GET /api/trend-calibration/latest/ re-attaches a running job
```

## File Changes

| File | Action | Description |
|------|--------|-------------|
| `backend/predictions/migrations/0036_importjob_params.py` | Create | `params` JSONField on ImportJob |
| `backend/predictions/models.py` | Modify | `params = models.JSONField(default=dict)` |
| `backend/predictions/management/commands/run_trend_calibration.py` | Create | Job wrapper around `backtest_trends` |
| `backend/predictions/api/serializers.py` | Modify | `CalibrationJobSerializer` |
| `backend/predictions/api/views.py` | Modify | `TrendCalibrationViewSet` + worker |
| `backend/predictions/api/urls.py` | Modify | register `trend-calibration` router |
| `backend/predictions/api/tests.py` + `predictions/tests.py` | Modify | API + command tests |
| `frontend/src/api/client.ts` | Modify | Attach session token |
| `frontend/src/features/calibracion/{types,api,CalibracionPage}.tsx` | Create | Module |
| `frontend/src/app/routes.tsx`, `components/AppHeader.tsx` | Modify | Route + link |

## Interfaces

```python
# POST /api/trend-calibration/start/
{start_date, end_date, competitions?, markets?, persist?} → 201 CalibrationJob | 400 | 409
# GET /api/trend-calibration/{id}/ → CalibrationJob | 404
# POST /api/trend-calibration/{id}/cancel/ → CalibrationJob
# GET /api/trend-calibration/latest/ → CalibrationJob | null
CalibrationJob = {id, status, created_at, started_at, completed_at, competitions,
                  seasons, params, progress_percentage, current_step,
                  cancel_requested, error_message, logs}
```

## Testing Strategy

| Layer | What | How |
|-------|------|-----|
| Command | params→kwargs wiring, persist gating, cancel, missing dates, unknown job | mock `call_command` inside the module |
| API | 401, 201+mock worker, 409, retrieve/404, cancel, latest | `force_authenticate` + mock worker |
| Frontend | token header, page login-gate, start/cancel/poll, header link | vi.mock client + auth queries |

## Threat Matrix

N/A — no routing, shell, subprocess, VCS/PR automation, executable-file
classification, or process-integration boundary (management command invoked via
`call_command`, same as `run_full_sync`).

## Migration / Rollout

One additive migration (default `{}`); existing rows unaffected. Old cached jobs
(empty params) simply don't match `params__kind='trend_calibration'` queries.

## Open Questions

None.
