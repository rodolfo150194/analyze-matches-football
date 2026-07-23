import { describe, expect, it } from 'vitest'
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
  it('defaults to null', () => {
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
})
