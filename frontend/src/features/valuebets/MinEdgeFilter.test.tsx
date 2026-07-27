import { useState } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { MinEdgeFilter } from './MinEdgeFilter'

/** Mirrors how `ValueBetsPage` actually wires this — state lifted so the input re-renders after each keystroke. */
function ControlledMinEdgeFilter({ onChange }: { onChange: (minEdge: number) => void }) {
  const [minEdge, setMinEdge] = useState(0.03)
  return (
    <MinEdgeFilter
      minEdge={minEdge}
      onChange={(value) => {
        setMinEdge(value)
        onChange(value)
      }}
    />
  )
}

describe('MinEdgeFilter', () => {
  it('shows the current min-edge value as a percentage', () => {
    render(<MinEdgeFilter minEdge={0.03} onChange={vi.fn()} />)

    expect(screen.getByRole('spinbutton', { name: /edge mínimo/i })).toHaveValue(3)
  })

  it('calls onChange with a fraction when the user types a new percentage', async () => {
    const user = userEvent.setup()
    const onChange = vi.fn()
    render(<ControlledMinEdgeFilter onChange={onChange} />)

    const input = screen.getByRole('spinbutton', { name: /edge mínimo/i })
    await user.clear(input)
    await user.type(input, '5')

    expect(onChange).toHaveBeenLastCalledWith(0.05)
  })
})
