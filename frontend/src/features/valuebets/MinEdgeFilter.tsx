/** Displays/edits `min_edge` as a whole percentage; the query param stays a fraction (0.03 <-> 3). */
export function MinEdgeFilter({
  minEdge,
  onChange,
}: {
  minEdge: number
  onChange: (minEdge: number) => void
}) {
  return (
    <label className="flex items-center gap-2 text-sm text-text-secondary">
      Edge mínimo
      <input
        type="number"
        aria-label="Edge mínimo"
        min={0}
        max={100}
        step={0.5}
        value={Math.round(minEdge * 1000) / 10}
        onChange={(e) => {
          const percent = e.target.value === '' ? 0 : Number(e.target.value)
          onChange(percent / 100)
        }}
        className="w-20 rounded-pill border border-border-strong bg-panel px-3 py-2 text-sm text-text-primary outline-none"
      />
      %
    </label>
  )
}
