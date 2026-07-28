import {
  INSIGHT_CATEGORY_LABELS,
  INSIGHT_SCOPE_LABELS,
  confidenceTone,
  insightScopeRows,
  insightSentence,
} from './selectors'
import type { InsightCategory, InsightScopeName } from './types'

const SCOPES: InsightScopeName[] = ['h2h', 'home', 'away']

/**
 * One Insights category: a strategy banner (agreeing-scope sentences tinted
 * by confidence, or a neutral "Sin señal clara" state) above 3 independent
 * scope columns (H2H/Local/Visitante), each with its own distribution rows.
 */
export function InsightCategoryCard({
  category,
  homeTeamName,
  awayTeamName,
}: {
  category: InsightCategory
  homeTeamName: string
  awayTeamName: string
}) {
  const { key, scopes, strategy } = category

  return (
    <div className="rounded-card border border-border-subtle bg-panel p-6">
      <h3 className="mb-4 font-display text-sm font-semibold uppercase tracking-[0.08em] text-text-secondary">
        {INSIGHT_CATEGORY_LABELS[key]}
      </h3>

      {strategy ? (
        <div
          className={`mb-5 flex flex-col gap-1 rounded-card border border-border-subtle p-3 text-[13px] font-semibold ${confidenceTone(strategy.confidence)}`}
        >
          {strategy.agreeing_scopes.map((scope) => {
            const candidate = strategy.scopes[scope]
            if (!candidate) return null
            return (
              <p key={scope}>
                {insightSentence(key, strategy.market, strategy.line, scope, candidate, {
                  home: homeTeamName,
                  away: awayTeamName,
                })}
              </p>
            )
          })}
        </div>
      ) : (
        <p className="mb-5 text-[13px] text-text-muted">Sin señal clara.</p>
      )}

      <div className="grid grid-cols-3 gap-4">
        {SCOPES.map((scope) => (
          <div key={scope}>
            <h4 className="mb-2 text-center text-[11px] font-semibold uppercase tracking-[0.05em] text-text-muted">
              {INSIGHT_SCOPE_LABELS[scope]}
            </h4>
            <div className="flex flex-col">
              {insightScopeRows(key, scopes[scope]).map((row) => (
                <div
                  key={row.label}
                  className="flex items-center justify-between gap-2 border-b border-border-subtle py-2 text-[12px]"
                >
                  <span className="text-text-secondary">{row.label}</span>
                  <span className="font-semibold">{row.value}</span>
                </div>
              ))}
            </div>
          </div>
        ))}
      </div>
    </div>
  )
}
