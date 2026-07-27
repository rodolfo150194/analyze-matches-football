import { useState } from 'react'
import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { BankrollInput } from './BankrollInput'

/** Mirrors how `ValueBetsPage` actually wires this — state lifted so the input re-renders after each keystroke. */
function ControlledBankrollInput({ onChange }: { onChange: (bankroll: number | null) => void }) {
  const [bankroll, setBankroll] = useState<number | null>(null)
  return (
    <BankrollInput
      bankroll={bankroll}
      onChange={(value) => {
        setBankroll(value)
        onChange(value)
      }}
    />
  )
}

describe('BankrollInput', () => {
  it('shows an empty input when bankroll is null', () => {
    render(<BankrollInput bankroll={null} onChange={vi.fn()} />)

    expect(screen.getByRole('spinbutton', { name: /bankroll/i })).toHaveValue(null)
  })

  it('shows the current bankroll value', () => {
    render(<BankrollInput bankroll={1000} onChange={vi.fn()} />)

    expect(screen.getByRole('spinbutton', { name: /bankroll/i })).toHaveValue(1000)
  })

  it('calls onChange with null when cleared', async () => {
    const user = userEvent.setup()
    const onChange = vi.fn()
    render(<BankrollInput bankroll={1000} onChange={onChange} />)

    await user.clear(screen.getByRole('spinbutton', { name: /bankroll/i }))

    expect(onChange).toHaveBeenCalledWith(null)
  })

  it('calls onChange with a number when the user types a value', async () => {
    const user = userEvent.setup()
    const onChange = vi.fn()
    render(<ControlledBankrollInput onChange={onChange} />)

    await user.type(screen.getByRole('spinbutton', { name: /bankroll/i }), '500')

    expect(onChange).toHaveBeenLastCalledWith(500)
  })
})
