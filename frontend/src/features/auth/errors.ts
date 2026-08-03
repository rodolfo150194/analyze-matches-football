import type { AuthEnvelope } from '../../api/auth/types'

const FALLBACK_MESSAGE = 'Algo salió mal. Probá de nuevo.'

/** First field/form error message from an allauth response, if any. */
export function firstErrorMessage(envelope: AuthEnvelope | undefined): string | null {
  const error = envelope?.errors?.[0]
  return error ? error.message : null
}

export function hasPendingFlow(envelope: AuthEnvelope | undefined, flowId: string): boolean {
  return Boolean(envelope?.data?.flows?.some((flow) => flow.id === flowId))
}

export function genericErrorMessage(envelope: AuthEnvelope | undefined): string {
  return firstErrorMessage(envelope) ?? FALLBACK_MESSAGE
}
