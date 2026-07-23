import { beforeEach, describe, expect, it } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { SelectedLeagueProvider, useSelectedLeague } from './selected-league-context'

function TestConsumer() {
  const { selectedLeagueId, setSelectedLeagueId } = useSelectedLeague()
  return (
    <div>
      <span data-testid="value">{selectedLeagueId ?? 'none'}</span>
      <button onClick={() => setSelectedLeagueId(42)}>select</button>
    </div>
  )
}

describe('SelectedLeagueContext', () => {
  beforeEach(() => {
    window.localStorage.clear()
  })

  it('defaults to null when nothing is stored', () => {
    render(
      <SelectedLeagueProvider>
        <TestConsumer />
      </SelectedLeagueProvider>,
    )

    expect(screen.getByTestId('value')).toHaveTextContent('none')
  })

  it('shares and updates the selected league id between provider and consumer', async () => {
    const user = userEvent.setup()
    render(
      <SelectedLeagueProvider>
        <TestConsumer />
      </SelectedLeagueProvider>,
    )

    await user.click(screen.getByRole('button', { name: 'select' }))

    expect(screen.getByTestId('value')).toHaveTextContent('42')
  })

  it('persists the selection to localStorage', async () => {
    const user = userEvent.setup()
    render(
      <SelectedLeagueProvider>
        <TestConsumer />
      </SelectedLeagueProvider>,
    )

    await user.click(screen.getByRole('button', { name: 'select' }))

    expect(window.localStorage.getItem('onside:selectedLeagueId')).toBe('42')
  })

  it('restores the persisted value on mount', () => {
    window.localStorage.setItem('onside:selectedLeagueId', '7')

    render(
      <SelectedLeagueProvider>
        <TestConsumer />
      </SelectedLeagueProvider>,
    )

    expect(screen.getByTestId('value')).toHaveTextContent('7')
  })
})
