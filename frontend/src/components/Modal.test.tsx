import { describe, expect, it, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Modal } from './Modal'

function renderModal(onClose = vi.fn()) {
  render(
    <Modal title="Detalles" onClose={onClose}>
      <p>contenido</p>
    </Modal>,
  )
  return onClose
}

describe('Modal', () => {
  it('renders the title and children inside a dialog', () => {
    renderModal()

    expect(screen.getByRole('dialog', { name: 'Detalles' })).toBeInTheDocument()
    expect(screen.getByText('contenido')).toBeInTheDocument()
  })

  it('closes on Escape', async () => {
    const onClose = renderModal()
    const user = userEvent.setup()

    await user.keyboard('{Escape}')

    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('closes when the backdrop is clicked', async () => {
    const onClose = renderModal()
    const user = userEvent.setup()

    const dialog = screen.getByRole('dialog')
    // The backdrop is the wrapper's first child (before the dialog panel).
    const backdrop = dialog.parentElement?.firstChild as HTMLElement
    await user.click(backdrop)

    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('closes via the close button', async () => {
    const onClose = renderModal()
    const user = userEvent.setup()

    await user.click(screen.getByRole('button', { name: 'Cerrar' }))

    expect(onClose).toHaveBeenCalledTimes(1)
  })
})
