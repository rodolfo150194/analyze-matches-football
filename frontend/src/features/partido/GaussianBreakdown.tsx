import { useMatchGaussianQuery } from './api'
import type {
  GaussianHandicapMarket,
  GaussianMarketMeta,
  GaussianOverUnderMarket,
  GaussianParamsScope,
} from './types'
import type { TeamMini } from '../home/types'

function fmtPct(value: number): string {
  return `${(value * 100).toFixed(1)}%`
}

const SCOPE_LABEL: Record<GaussianParamsScope, string> = {
  competition_season: 'Liga + temporada',
  competition: 'Liga',
  default: 'Genérico',
}

/** Numeric ascending — line keys are strings on the wire. */
function sortedLines(lines: Record<string, unknown>): string[] {
  return Object.keys(lines).sort((a, b) => Number(a) - Number(b))
}

function MarketMeta({ meta }: { meta: GaussianMarketMeta }) {
  return (
    <p className="mb-3 text-[11px] text-text-muted">
      μ={meta.mu.toFixed(2)} σ={meta.sigma.toFixed(2)} · {SCOPE_LABEL[meta.params_scope]}
      {meta.sample_size !== null ? ` · n=${meta.sample_size}` : ''}
    </p>
  )
}

function ThreeWayRow({
  homeTeam,
  awayTeam,
  probabilities,
}: {
  homeTeam: TeamMini
  awayTeam: TeamMini
  probabilities: { home: number; draw: number; away: number }
}) {
  return (
    <div className="grid grid-cols-3 gap-3 text-center">
      {(
        [
          [homeTeam.name, probabilities.home],
          ['Empate', probabilities.draw],
          [awayTeam.name, probabilities.away],
        ] as const
      ).map(([label, value]) => (
        <div key={label} className="rounded-card border border-border-subtle bg-panel px-3 py-4">
          <p className="mb-1 truncate text-[11px] font-semibold uppercase tracking-[0.05em] text-text-muted">
            {label}
          </p>
          <p className="font-display text-2xl font-bold text-text-primary">{fmtPct(value)}</p>
        </div>
      ))}
    </div>
  )
}

function HandicapTable({
  market,
  homeTeam,
  awayTeam,
}: {
  market: GaussianHandicapMarket
  homeTeam: TeamMini
  awayTeam: TeamMini
}) {
  return (
    <table className="w-full text-[13px]">
      <thead>
        <tr className="border-b border-border-subtle text-[11px] uppercase tracking-[0.05em] text-text-muted">
          <th className="py-1.5 text-left font-semibold">Línea</th>
          <th className="py-1.5 text-right font-semibold">{homeTeam.tla}</th>
          <th className="py-1.5 text-right font-semibold">{awayTeam.tla}</th>
        </tr>
      </thead>
      <tbody>
        {sortedLines(market.lines).map((line) => (
          <tr key={line} className="border-b border-border-subtle last:border-0">
            <td className="py-1.5">{line}</td>
            <td className="py-1.5 text-right font-semibold">{fmtPct(market.lines[line].home)}</td>
            <td className="py-1.5 text-right font-semibold">{fmtPct(market.lines[line].away)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function OverUnderTable({ market }: { market: GaussianOverUnderMarket }) {
  return (
    <table className="w-full text-[13px]">
      <thead>
        <tr className="border-b border-border-subtle text-[11px] uppercase tracking-[0.05em] text-text-muted">
          <th className="py-1.5 text-left font-semibold">Línea</th>
          <th className="py-1.5 text-right font-semibold">Over</th>
          <th className="py-1.5 text-right font-semibold">Under</th>
        </tr>
      </thead>
      <tbody>
        {sortedLines(market.lines).map((line) => (
          <tr key={line} className="border-b border-border-subtle last:border-0">
            <td className="py-1.5">{line}</td>
            <td className="py-1.5 text-right font-semibold">{fmtPct(market.lines[line].over)}</td>
            <td className="py-1.5 text-right font-semibold">{fmtPct(market.lines[line].under)}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

/** Per-market latent-Gaussian probabilities for one match, independent of the Poisson `Prediction` model. */
export function GaussianBreakdown({
  matchId,
  homeTeam,
  awayTeam,
}: {
  matchId: number
  homeTeam: TeamMini
  awayTeam: TeamMini
}) {
  const query = useMatchGaussianQuery(matchId)

  if (query.isLoading) {
    return <p className="text-sm text-text-secondary">Cargando predicciones gauss…</p>
  }
  if (query.isError || !query.data) {
    return <p className="text-sm text-loss">No se pudieron cargar las predicciones gauss.</p>
  }

  const { markets } = query.data

  return (
    <div className="flex flex-col gap-8">
      <section>
        <h3 className="mb-2 text-[11px] font-semibold uppercase tracking-[0.05em] text-text-muted">1X2</h3>
        <MarketMeta meta={markets['1x2']} />
        <ThreeWayRow homeTeam={homeTeam} awayTeam={awayTeam} probabilities={markets['1x2'].probabilities} />
      </section>

      <div className="grid grid-cols-1 gap-8 lg:grid-cols-2">
        <section>
          <h3 className="mb-2 text-[11px] font-semibold uppercase tracking-[0.05em] text-text-muted">
            Hándicap asiático
          </h3>
          <MarketMeta meta={markets.handicap} />
          <HandicapTable market={markets.handicap} homeTeam={homeTeam} awayTeam={awayTeam} />
        </section>

        <section>
          <h3 className="mb-2 text-[11px] font-semibold uppercase tracking-[0.05em] text-text-muted">
            Goles Over/Under
          </h3>
          <MarketMeta meta={markets.over_under_goals} />
          <OverUnderTable market={markets.over_under_goals} />
        </section>

        <section>
          <h3 className="mb-2 text-[11px] font-semibold uppercase tracking-[0.05em] text-text-muted">
            Córners Over/Under
          </h3>
          <MarketMeta meta={markets.over_under_corners} />
          <OverUnderTable market={markets.over_under_corners} />
        </section>

        <section>
          <h3 className="mb-2 text-[11px] font-semibold uppercase tracking-[0.05em] text-text-muted">
            Tiros Over/Under
          </h3>
          <MarketMeta meta={markets.over_under_shots} />
          <OverUnderTable market={markets.over_under_shots} />
        </section>
      </div>

      <section className="mx-auto w-full max-w-xs">
        <h3 className="mb-2 text-center text-[11px] font-semibold uppercase tracking-[0.05em] text-text-muted">
          Ambos anotan (BTTS)
        </h3>
        <div className="rounded-card border border-border-subtle bg-panel px-3 py-4 text-center">
          <p className="font-display text-2xl font-bold text-text-primary">{fmtPct(markets.btts.probability)}</p>
          <p className="mt-1 text-[11px] text-text-muted">{SCOPE_LABEL[markets.btts.params_scope]}</p>
        </div>
      </section>
    </div>
  )
}
