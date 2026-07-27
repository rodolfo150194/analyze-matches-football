# Player-Stat Sync Coverage — Historical Backfill Runbook

One-off, manual catch-up for `Match.players_data` that was written before
this change existed (sdd/player-stat-sync-coverage). No new code: it just
runs the existing `normalize_match_events` -> `normalize_match_lineups` ->
`normalize_match_players` commands, in that exact order, unbounded.

Order is load-bearing: `normalize_match_lineups` needs the `MatchIncident`
rows `normalize_match_events` creates, and `normalize_match_players` only
*updates* the `MatchPlayerStats` rows `normalize_match_lineups` creates.

The recurring `sync_scheduled` tick only keeps the last
`NORMALIZE_PLAYERS_LOOKBACK_DAYS` (default 7) days of `normalize_match_players`
maintained — this runbook is for the historical backlog outside that window.

Windows convention: long runs MUST be detached via `Start-Process` --
`run_in_background` dies with the tool call. Logs go OUTSIDE the repo
(repo clutter is not gitignored).

```powershell
$backend = 'D:\Programacion\Proyectos\futbol_apuestas\football_django\backend'
$logs    = "$env:TEMP\onesite-backfill"; New-Item -ItemType Directory -Force $logs

# 1) Sanity, foreground, cheap - confirms parsing works before committing hours
cd $backend
python manage.py normalize_match_events  --dry-run --limit 50
python manage.py normalize_match_lineups --dry-run --limit 50
python manage.py normalize_match_players --dry-run --limit 50

# 2) Chunked smoke run, foreground - verify real rows land
python manage.py normalize_match_events  --limit 200
python manage.py normalize_match_lineups --limit 200
python manage.py normalize_match_players --limit 200

# 3) Full unbounded backfill, detached, strictly sequential. Off-peak;
#    stop the `scheduler` compose service first so it doesn't compete.
Start-Process powershell -ArgumentList '-NoProfile','-Command', @"
cd '$backend'
python manage.py normalize_match_events  *>&1 | Tee-Object '$logs\events.log'
python manage.py normalize_match_lineups *>&1 | Tee-Object '$logs\lineups.log'
python manage.py normalize_match_players *>&1 | Tee-Object '$logs\players.log'
"@
```

Step 3 runs `normalize_match_players` WITHOUT `--since-days` on purpose --
full history. Repeat the same unbounded step weekly-ish to catch matches
whose `players_data` was backfilled after they left the 7-day window.

## Verifying coverage after the backfill

```python
MatchPlayerStats.objects.filter(shots__isnull=False).count()
Match.objects.filter(players_data__isnull=False).count()
```

Compare the two counts to confirm the backlog was cleared.
