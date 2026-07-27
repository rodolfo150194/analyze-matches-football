/** Client-side-only bankroll (no backend model) — clearing the input goes back to `null` (percentage-only display). */
export function BankrollInput({
  bankroll,
  onChange,
}: {
  bankroll: number | null
  onChange: (bankroll: number | null) => void
}) {
  return (
    <label className="flex items-center gap-2 text-sm text-text-secondary">
      Bankroll
      <input
        type="number"
        aria-label="Bankroll"
        min={0}
        value={bankroll ?? ''}
        onChange={(e) => onChange(e.target.value === '' ? null : Number(e.target.value))}
        placeholder="Opcional"
        className="w-28 rounded-pill border border-border-strong bg-panel px-3 py-2 text-sm text-text-primary outline-none"
      />
    </label>
  )
}
