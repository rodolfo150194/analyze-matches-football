import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useLoginMutation } from '../../api/auth/queries'
import { genericErrorMessage, hasPendingFlow } from './errors'
import { GoogleLoginButton } from './GoogleLoginButton'

export function LoginPage() {
  const navigate = useNavigate()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const loginMutation = useLoginMutation()

  const envelope = loginMutation.data
  const needsVerification = hasPendingFlow(envelope, 'verify_email')

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    loginMutation.mutate(
      { email, password },
      {
        onSuccess: (data) => {
          if (data.meta?.is_authenticated) navigate('/')
        },
      },
    )
  }

  return (
    <div className="mx-auto flex max-w-sm flex-col gap-6 px-6 py-14 sm:px-0">
      <h1 className="font-display text-[28px] font-bold tracking-tight">Iniciar sesión</h1>

      <form onSubmit={handleSubmit} className="flex flex-col gap-4">
        <input
          type="email"
          required
          autoComplete="email"
          placeholder="Correo electrónico"
          value={email}
          onChange={(e) => setEmail(e.target.value)}
          className="rounded-pill border border-border-strong bg-panel px-4 py-2.5 text-sm text-text-primary outline-none"
        />
        <input
          type="password"
          required
          autoComplete="current-password"
          placeholder="Contraseña"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          className="rounded-pill border border-border-strong bg-panel px-4 py-2.5 text-sm text-text-primary outline-none"
        />

        {envelope && !envelope.meta?.is_authenticated && needsVerification && (
          <p className="text-sm text-text-secondary">
            Tenés que verificar tu correo antes de iniciar sesión. Revisá tu bandeja de entrada.
          </p>
        )}
        {envelope && !envelope.meta?.is_authenticated && !needsVerification && (
          <p className="text-sm text-loss">{genericErrorMessage(envelope)}</p>
        )}

        <button
          type="submit"
          disabled={loginMutation.isPending}
          className="rounded-pill bg-accent px-[18px] py-2.5 text-xs font-bold uppercase tracking-[0.03em] text-bg disabled:opacity-50"
        >
          {loginMutation.isPending ? 'Ingresando…' : 'Ingresar'}
        </button>
      </form>

      <GoogleLoginButton />

      <p className="text-sm text-text-secondary">
        ¿No tenés cuenta? <Link to="/register" className="text-accent">Registrate</Link>
      </p>
    </div>
  )
}
