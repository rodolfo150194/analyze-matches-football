import { useEffect, useMemo, useRef, useState } from 'react'
import { useLeaguesQuery, useMatchdaysQuery, useSeasonsQuery } from '../../api/leagues'
import { useMatchesQuery } from '../home/api'
import { groupCompetitionsByCountry } from '../home/selectors'
import type { MatchListItem } from '../home/types'
import {
  useCalibrationJobQuery,
  useCancelCalibrationMutation,
  useLatestCalibrationQuery,
  useStartCalibrationMutation,
} from './api'
import type { BacktestReport, StartCalibrationParams } from './types'

type CalibrationMode = 'range' | 'jornada' | 'match'

/** `backtest_trends` interprets dates in the server's active timezone, so a
 * match near a day boundary in UTC can fall outside a tight one-day window —
 * padding a day on each side keeps the derived range safe. */
function dateRangeFromMatches(matches: MatchListItem[]): { start_date: string; end_date: string } | null {
  if (matches.length === 0) return null
  const timestamps = matches.map((m) => new Date(m.utc_date).getTime())
  const DAY_MS = 24 * 60 * 60 * 1000
  const toDateString = (t: number) => new Date(t).toISOString().slice(0, 10)
  return {
    start_date: toDateString(Math.min(...timestamps) - DAY_MS),
    end_date: toDateString(Math.max(...timestamps) + DAY_MS),
  }
}

function fmtPct(value: number): string {
  return `${(value * 100).toFixed(1)}%`
}

function parseReport(resultCounts: string | null): BacktestReport | null {
  if (!resultCounts) return null
  try {
    return JSON.parse(resultCounts) as BacktestReport
  } catch {
    return null
  }
}

function BacktestReportView({ report, competitionCodeById }: { report: BacktestReport; competitionCodeById: Map<number, string> }) {
  const { confidence_calibration: sweep, ...marketReports } = report
  const markets = Object.entries(marketReports) as [string, Record<string, { events: number; fired_events: number; baseline: number; precision: number; lift: number }>][]
  const sweepEntries = Object.entries(sweep)

  return (
    <div className="mb-8 flex flex-col gap-6">
      {markets.map(([market, byCompetition]) => (
        <div key={market}>
          <h3 className="mb-2 font-display text-sm font-bold">{market}</h3>
          <table className="w-full text-[13px]">
            <thead>
              <tr className="border-b border-border-subtle text-[11px] uppercase tracking-[0.05em] text-text-muted">
                <th className="py-1.5 text-left font-semibold">Competición</th>
                <th className="py-1.5 text-right font-semibold">Eventos</th>
                <th className="py-1.5 text-right font-semibold">Baseline</th>
                <th className="py-1.5 text-right font-semibold">Precisión</th>
                <th className="py-1.5 text-right font-semibold">Lift</th>
              </tr>
            </thead>
            <tbody>
              {Object.entries(byCompetition).map(([competitionId, entry]) => (
                <tr key={competitionId} className="border-b border-border-subtle last:border-0">
                  <td className="py-1.5">{competitionCodeById.get(Number(competitionId)) ?? `#${competitionId}`}</td>
                  <td className="py-1.5 text-right">{entry.events}</td>
                  <td className="py-1.5 text-right">{fmtPct(entry.baseline)}</td>
                  <td className="py-1.5 text-right">{fmtPct(entry.precision)}</td>
                  <td className={`py-1.5 text-right font-semibold ${entry.lift > 0 ? 'text-accent' : ''}`}>
                    {entry.lift >= 0 ? '+' : ''}
                    {fmtPct(entry.lift)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ))}

      {sweepEntries.length > 0 && (
        <div>
          <h3 className="mb-2 font-display text-sm font-bold">Barrido de confianza</h3>
          <table className="w-full text-[13px]">
            <thead>
              <tr className="border-b border-border-subtle text-[11px] uppercase tracking-[0.05em] text-text-muted">
                <th className="py-1.5 text-left font-semibold">Competición</th>
                <th className="py-1.5 text-right font-semibold">Confianza</th>
                <th className="py-1.5 text-right font-semibold">Precisión</th>
                <th className="py-1.5 text-right font-semibold">Lift</th>
              </tr>
            </thead>
            <tbody>
              {sweepEntries.map(([competitionId, result]) => (
                <tr key={competitionId} className="border-b border-border-subtle last:border-0">
                  <td className="py-1.5">{competitionCodeById.get(Number(competitionId)) ?? `#${competitionId}`}</td>
                  {result ? (
                    <>
                      <td className="py-1.5 text-right">{fmtPct(result.confidence_level)}</td>
                      <td className="py-1.5 text-right">{fmtPct(result.precision)}</td>
                      <td className="py-1.5 text-right font-semibold">
                        {result.lift >= 0 ? '+' : ''}
                        {fmtPct(result.lift)}
                      </td>
                    </>
                  ) : (
                    <td className="py-1.5 text-right text-text-muted" colSpan={3}>
                      sin nivel candidato suficiente
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  )
}

const ACTIVE_STATUSES = new Set(['pending', 'running'])

const STATUS_LABEL: Record<string, string> = {
  pending: 'Pendiente',
  running: 'En ejecución',
  completed: 'Completado',
  cancelled: 'Cancelado',
  failed: 'Fallido',
}

export function CalibracionPage() {
  const [jobId, setJobId] = useState<number | null>(null)
  const [form, setForm] = useState({
    start_date: '',
    end_date: '',
    competitions: '',
    markets: '',
    min_events: '',
    min_matches: '',
    persist: true,
  })

  const [mode, setMode] = useState<CalibrationMode>('range')
  const [competitionId, setCompetitionId] = useState<number | null>(null)
  const [seasonOverride, setSeasonOverride] = useState<number | null>(null)
  const [matchday, setMatchday] = useState<number | null>(null)
  const [selectedMatchId, setSelectedMatchId] = useState<number | null>(null)

  // Re-attach to a running job across reloads (design: latest re-attach).
  const latestQuery = useLatestCalibrationQuery(true)
  const latestJob = latestQuery.data?.job ?? null

  useEffect(() => {
    if (latestJob && ACTIVE_STATUSES.has(latestJob.status)) {
      setJobId((current) => current ?? latestJob.id)
    }
  }, [latestJob])

  const jobQuery = useCalibrationJobQuery(jobId)
  const job = jobQuery.data ?? latestJob
  const isActive = job !== null && ACTIVE_STATUSES.has(job.status)

  const leaguesQuery = useLeaguesQuery()
  const leagues = leaguesQuery.data?.results ?? []
  const competitionGroups = useMemo(
    () => groupCompetitionsByCountry(leaguesQuery.data?.results ?? []),
    [leaguesQuery.data],
  )
  const competitionCodeById = useMemo(
    () => new Map((leaguesQuery.data?.results ?? []).map((league) => [league.id, league.code])),
    [leaguesQuery.data],
  )
  const report = useMemo(() => parseReport(job?.result_counts ?? null), [job?.result_counts])

  const startMutation = useStartCalibrationMutation()
  const cancelMutation = useCancelCalibrationMutation(jobId)

  // Jornada/partido picker: competición -> temporada -> jornada -> partidos.
  const league = leagues.find((l) => l.id === competitionId) ?? null
  const seasonsQuery = useSeasonsQuery(competitionId)
  const seasons = seasonsQuery.data ?? []
  const season = seasonOverride ?? league?.current_season ?? seasons[0] ?? null

  const matchdaysQuery = useMatchdaysQuery(competitionId, season)
  const matchdays = matchdaysQuery.data ?? []

  const pickerEnabled = mode !== 'range' && competitionId !== null && season !== null && matchday !== null
  const jornadaMatchesQuery = useMatchesQuery({
    competition: competitionId ?? undefined,
    season: season ?? undefined,
    matchday: matchday ?? undefined,
    pageSize: 100,
    enabled: pickerEnabled,
  })
  const jornadaMatches = jornadaMatchesQuery.data?.results ?? []
  const selectedMatch = jornadaMatches.find((m) => m.id === selectedMatchId) ?? null

  const derivedRange =
    mode === 'jornada'
      ? dateRangeFromMatches(jornadaMatches)
      : mode === 'match'
        ? dateRangeFromMatches(selectedMatch ? [selectedMatch] : [])
        : null

  useEffect(() => {
    setSeasonOverride(null)
    setMatchday(null)
    setSelectedMatchId(null)
  }, [competitionId])

  useEffect(() => {
    setMatchday(null)
    setSelectedMatchId(null)
  }, [season])

  useEffect(() => {
    setSelectedMatchId(null)
  }, [matchday])

  const logsRef = useRef<HTMLPreElement>(null)
  useEffect(() => {
    if (logsRef.current) {
      logsRef.current.scrollTop = logsRef.current.scrollHeight
    }
  }, [job?.logs])

  const range = mode === 'range' ? { start_date: form.start_date, end_date: form.end_date } : derivedRange
  const canSubmit = range !== null

  function handleSubmit(event: React.FormEvent) {
    event.preventDefault()
    if (range === null) return

    const body: StartCalibrationParams = { ...range, persist: form.persist }

    if (mode === 'range') {
      if (form.competitions.trim()) body.competitions = form.competitions.trim()
    } else if (league) {
      body.competitions = league.code
    }
    if (form.markets.trim()) body.markets = form.markets.trim()
    if (form.min_events.trim()) body.min_events = Number(form.min_events)
    if (form.min_matches.trim()) body.min_matches = Number(form.min_matches)

    startMutation.mutate(body, {
      onSuccess: (started) => setJobId(started.id),
    })
  }

  return (
    <div className="mx-auto max-w-3xl px-6 py-10 sm:px-10 sm:py-14">
      <h1 className="mb-2 font-display text-[32px] font-bold tracking-tight">Calibración de tendencias</h1>
      <p className="mb-8 text-sm leading-relaxed text-text-secondary">
        Ejecuta el backtest walk-forward del badge tendencia/contra-tendencia: hit-rate y lift por
        mercado/competición (A) y el barrido de niveles de confianza (G). Con “persistir”, los
        resultados se guardan en <code>TrendCalibrationParams</code> y la app los usa como nivel de
        confianza del CI.
      </p>

      {job && (
        <section className="mb-8 rounded-card border border-border-subtle bg-panel p-6" aria-live="polite">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-3">
            <div>
              <p className="font-display text-lg font-bold text-text-primary">
                {STATUS_LABEL[job.status] ?? job.status}
              </p>
              <p className="text-xs text-text-muted">{job.current_step}</p>
            </div>
            <div className="flex items-center gap-3">
              {isActive && (
                <button
                  type="button"
                  onClick={() => cancelMutation.mutate()}
                  disabled={cancelMutation.isPending}
                  className="whitespace-nowrap rounded-pill border border-border-strong bg-transparent px-[18px] py-2 text-xs font-bold uppercase tracking-[0.03em] text-text-primary disabled:opacity-50"
                >
                  Cancelar
                </button>
              )}
              <span className="font-display text-2xl font-bold text-accent">{job.progress_percentage}%</span>
            </div>
          </div>

          <div className="mb-4 h-2 w-full overflow-hidden rounded-pill bg-border-subtle">
            <div
              className="h-full bg-accent transition-[width] duration-500"
              style={{ width: `${job.progress_percentage}%` }}
            />
          </div>

          {job.error_message && (
            <p className="mb-3 text-sm text-loss">
              <span className="font-bold">Error:</span> {job.error_message}
            </p>
          )}

          {report && <BacktestReportView report={report} competitionCodeById={competitionCodeById} />}

          <details>
            <summary className="mb-2 cursor-pointer text-xs font-bold uppercase tracking-[0.06em] text-text-muted">
              Logs
            </summary>
            <pre
              ref={logsRef}
              className="max-h-64 overflow-y-auto whitespace-pre-wrap font-mono text-xs leading-relaxed text-text-secondary"
            >
              {job.logs || 'Sin logs todavía…'}
            </pre>
          </details>
        </section>
      )}

      <form
        onSubmit={handleSubmit}
        className="rounded-card border border-border-subtle bg-panel p-6"
        aria-label="Ejecutar backtest de calibración"
      >
        <div
          role="radiogroup"
          aria-label="Alcance"
          className="flex flex-wrap gap-2"
        >
          {(
            [
              ['range', 'Rango de fechas'],
              ['jornada', 'Jornada'],
              ['match', 'Partido específico'],
            ] as [CalibrationMode, string][]
          ).map(([value, label]) => (
            <button
              key={value}
              type="button"
              role="radio"
              aria-checked={mode === value}
              onClick={() => setMode(value)}
              className={`rounded-pill border px-4 py-2 text-xs font-bold uppercase tracking-[0.03em] ${
                mode === value
                  ? 'border-accent bg-accent text-white'
                  : 'border-border-strong bg-transparent text-text-primary'
              }`}
            >
              {label}
            </button>
          ))}
        </div>

        {mode === 'range' && (
          <div className="mt-4 grid gap-4 sm:grid-cols-2">
            <label className="flex flex-col gap-1.5 text-xs font-bold uppercase tracking-[0.06em] text-text-muted">
              Fecha inicio
              <input
                type="date"
                required
                value={form.start_date}
                onChange={(e) => setForm({ ...form, start_date: e.target.value })}
                className="rounded-pill border border-border-strong bg-bg px-4 py-2.5 text-sm font-normal normal-case text-text-primary outline-none"
              />
            </label>
            <label className="flex flex-col gap-1.5 text-xs font-bold uppercase tracking-[0.06em] text-text-muted">
              Fecha fin
              <input
                type="date"
                required
                value={form.end_date}
                onChange={(e) => setForm({ ...form, end_date: e.target.value })}
                className="rounded-pill border border-border-strong bg-bg px-4 py-2.5 text-sm font-normal normal-case text-text-primary outline-none"
              />
            </label>
          </div>
        )}

        {mode !== 'range' && (
          <div className="mt-4 flex flex-col gap-4">
            <div className="grid gap-4 sm:grid-cols-3">
              <label className="flex flex-col gap-1.5 text-xs font-bold uppercase tracking-[0.06em] text-text-muted">
                Competición
                <select
                  value={competitionId ?? ''}
                  onChange={(e) => setCompetitionId(e.target.value === '' ? null : Number(e.target.value))}
                  className="rounded-pill border border-border-strong bg-bg px-4 py-2.5 text-sm font-normal normal-case text-text-primary outline-none"
                >
                  <option value="">Elegir…</option>
                  {competitionGroups.map((group) => (
                    <optgroup key={group.country} label={group.country}>
                      {group.competitions.map((competition) => (
                        <option key={competition.id} value={competition.id}>
                          {competition.name}
                        </option>
                      ))}
                    </optgroup>
                  ))}
                </select>
              </label>
              <label className="flex flex-col gap-1.5 text-xs font-bold uppercase tracking-[0.06em] text-text-muted">
                Temporada
                <select
                  value={season ?? ''}
                  onChange={(e) => setSeasonOverride(Number(e.target.value))}
                  disabled={seasons.length === 0}
                  className="rounded-pill border border-border-strong bg-bg px-4 py-2.5 text-sm font-normal normal-case text-text-primary outline-none disabled:opacity-50"
                >
                  {seasons.length === 0 && <option value="">—</option>}
                  {seasons.map((s) => (
                    <option key={s} value={s}>
                      {s}
                    </option>
                  ))}
                </select>
              </label>
              <label className="flex flex-col gap-1.5 text-xs font-bold uppercase tracking-[0.06em] text-text-muted">
                Jornada
                <select
                  value={matchday ?? ''}
                  onChange={(e) => setMatchday(e.target.value === '' ? null : Number(e.target.value))}
                  disabled={matchdays.length === 0}
                  className="rounded-pill border border-border-strong bg-bg px-4 py-2.5 text-sm font-normal normal-case text-text-primary outline-none disabled:opacity-50"
                >
                  <option value="">Elegir…</option>
                  {matchdays.map((md) => (
                    <option key={md} value={md}>
                      Jornada {md}
                    </option>
                  ))}
                </select>
              </label>
            </div>

            {mode === 'match' && jornadaMatches.length > 0 && (
              <label className="flex flex-col gap-1.5 text-xs font-bold uppercase tracking-[0.06em] text-text-muted">
                Partido
                <select
                  value={selectedMatchId ?? ''}
                  onChange={(e) => setSelectedMatchId(e.target.value === '' ? null : Number(e.target.value))}
                  className="rounded-pill border border-border-strong bg-bg px-4 py-2.5 text-sm font-normal normal-case text-text-primary outline-none"
                >
                  <option value="">Elegir…</option>
                  {jornadaMatches.map((match) => (
                    <option key={match.id} value={match.id}>
                      {match.home_team.name} vs {match.away_team.name} ({match.utc_date.slice(0, 10)})
                    </option>
                  ))}
                </select>
              </label>
            )}

            {pickerEnabled && jornadaMatchesQuery.isLoading && (
              <p className="text-xs text-text-muted">Cargando partidos…</p>
            )}
            {pickerEnabled && jornadaMatchesQuery.isSuccess && jornadaMatches.length === 0 && (
              <p className="text-xs text-text-muted">No hay partidos para esta selección.</p>
            )}
            {derivedRange && (
              <p className="text-xs text-text-muted">
                Rango usado: <span className="font-semibold">{derivedRange.start_date}</span> →{' '}
                <span className="font-semibold">{derivedRange.end_date}</span>
              </p>
            )}
          </div>
        )}

        <div className="mt-4 grid gap-4 sm:grid-cols-2">
          {mode === 'range' && (
            <label className="flex flex-col gap-1.5 text-xs font-bold uppercase tracking-[0.06em] text-text-muted">
              Competiciones (opcional)
              <input
                type="text"
                placeholder="PL,PD,BL1"
                value={form.competitions}
                onChange={(e) => setForm({ ...form, competitions: e.target.value })}
                className="rounded-pill border border-border-strong bg-bg px-4 py-2.5 text-sm font-normal normal-case text-text-primary outline-none"
              />
            </label>
          )}
          <label className="flex flex-col gap-1.5 text-xs font-bold uppercase tracking-[0.06em] text-text-muted">
            Mercados (opcional)
            <input
              type="text"
              placeholder="over_25,btts"
              value={form.markets}
              onChange={(e) => setForm({ ...form, markets: e.target.value })}
              className="rounded-pill border border-border-strong bg-bg px-4 py-2.5 text-sm font-normal normal-case text-text-primary outline-none"
            />
          </label>
        </div>

        <details className="mt-4">
          <summary className="cursor-pointer text-xs font-bold uppercase tracking-[0.06em] text-text-muted">
            Avanzado (mínimos estadísticos)
          </summary>
          <p className="mt-2 mb-3 text-xs text-text-secondary">
            Por defecto se exigen 20 eventos y 30 partidos para reportar algo. Para una jornada o un
            partido, bajalos o el reporte va a salir vacío.
          </p>
          <div className="grid gap-4 sm:grid-cols-2">
            <label className="flex flex-col gap-1.5 text-xs font-bold uppercase tracking-[0.06em] text-text-muted">
              Mín. eventos (default 20)
              <input
                type="number"
                min={1}
                value={form.min_events}
                onChange={(e) => setForm({ ...form, min_events: e.target.value })}
                className="rounded-pill border border-border-strong bg-bg px-4 py-2.5 text-sm font-normal normal-case text-text-primary outline-none"
              />
            </label>
            <label className="flex flex-col gap-1.5 text-xs font-bold uppercase tracking-[0.06em] text-text-muted">
              Mín. partidos (default 30)
              <input
                type="number"
                min={1}
                value={form.min_matches}
                onChange={(e) => setForm({ ...form, min_matches: e.target.value })}
                className="rounded-pill border border-border-strong bg-bg px-4 py-2.5 text-sm font-normal normal-case text-text-primary outline-none"
              />
            </label>
          </div>
        </details>

        <label className="mt-5 flex items-center gap-2.5 text-sm text-text-primary">
          <input
            type="checkbox"
            checked={form.persist}
            onChange={(e) => setForm({ ...form, persist: e.target.checked })}
            className="h-4 w-4 accent-accent"
          />
          <span>
            Persistir en <code className="rounded-pill bg-bg px-1.5 py-0.5 text-xs">TrendCalibrationParams</code>{' '}
            <span className="text-text-muted">(equivale a <code>--persist --confirm</code>)</span>
          </span>
        </label>

        {startMutation.isError && (
          <p className="mt-3 text-sm text-loss">No se pudo iniciar la calibración. Intenta de nuevo.</p>
        )}

        <button
          type="submit"
          disabled={isActive || startMutation.isPending || !canSubmit}
          className="mt-6 w-full rounded-pill bg-accent px-[18px] py-3 text-xs font-bold uppercase tracking-[0.03em] text-white transition-colors hover:bg-accent-hover disabled:opacity-50 sm:w-auto"
        >
          {isActive ? 'Calibración en curso…' : 'Ejecutar backtest'}
        </button>
      </form>
    </div>
  )
}
