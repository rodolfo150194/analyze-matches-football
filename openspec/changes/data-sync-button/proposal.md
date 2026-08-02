# Proposal: Data Sync Button with Floating Progress Console

## Problem

Keeping the database up to date requires running a multi-command flow manually
(`sync_up_to_date_worker.ps1`: `sync_scheduled` per season + `complement_sofascore`),
or waiting for the Docker `scheduler` service. There is no UI trigger, and no
visibility into progress/logs while a sync runs. A half-finished `ImportJob`
infrastructure (model + `LogCapturingStringIO` + `run_import_job` command) exists
but was never wired to views, URLs, or the frontend.

## Goal

A "Sincronizar datos" button in the header that starts the complete update flow
as a tracked background job. A small floating window (bottom-right) shows a
progress bar and can expand to show detailed streaming logs. The job survives
page refreshes (persisted active job id) and can be cancelled.

## Scope

- Backend: new `run_full_sync` management command (single job: sync_scheduled for
  each resolved season → complement_sofascore → calculate_stats), reusing
  `ImportJob` + `LogCapturingStringIO`.
- Backend: API endpoints — `POST /api/sync/start/`, `GET /api/sync/jobs/<id>/`,
  `POST /api/sync/jobs/<id>/cancel/` — with a small serializer.
- Frontend: `POST` support in `api/client.ts`; `features/sync/` module with
  types/api/context/dock/button; wiring into `AppHeader` and `App`.

## Non-Goals

- Not replacing the Docker `scheduler` (manual trigger only, button is a complement).
- No auth gating (app has no auth yet; matches existing read-only API).
- No re-implementation of `ImportJob` or the log-capture stream.

## Risks / Rollback

- Risk: a sync job holding the dev server thread pool. Mitigation: run the job in a
  daemon thread spawned by the start view; endpoint returns immediately.
- Risk: jobs crash on missing API keys. Mitigation: status `failed` + `error_message`
  surfaced in the dock; retry possible via the button.
- Rollback: remove the frontend module + revert header/App wiring; endpoints/command
  are additive and harmless if left.

## Proposal question round (assumptions to confirm)

1. Default seasons for the flow: resolved from `settings.SYNC_SEASON` (current year
   fallback). Should the button let the user pick seasons? (Assumed: no — keep it a
   simple one-click "update everything".)
2. Auto-start a job on page load if a running job exists? (Assumed: yes — persist
   active job id in localStorage and re-attach on reload.)
