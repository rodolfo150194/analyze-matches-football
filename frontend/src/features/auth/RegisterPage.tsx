import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useSignupMutation } from '../../api/auth/queries'
import { genericErrorMessage, hasPendingFlow } from './errors'
import { GoogleLoginButton } from './GoogleLoginButton'

export function RegisterPage() {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [passwordConfirm, setPasswordConfirm] = useState('')
  const [mismatchError, setMismatchError] = useState(false)
  const signupMutation = useSignupMutation()

  const envelope = signupMutation.data
  const signupSent = Boolean(envelope) && hasPendingFlow(envelope, 'verify_email')

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    if (password !== passwordConfirm) {
      setMismatchError(true)
      return
    }
    setMismatchError(false)
    signupMutation.mutate({ email, password })
  }

  if (signupSent) {
    return (
      <div className="mx-auto flex max-w-sm flex-col gap-4 px-6 py-14 text-center sm:px-0">
        <h1 className="font-display text-[28px] font-bold tracking-tight">Revisá tu correo</h1>
        <p className="text-sm text-text-secondary">
          Te enviamos un enlace de verificación a <strong>{email}</strong>. Confirmalo para poder
          iniciar sesión.
        </p>
        <Link to="/login" className="text-sm text-accent">
          Volver a iniciar sesión
        </Link>
      </div>
    )
  }

  return (
    <div className="mx-auto flex max-w-sm flex-col gap-6 px-6 py-14 sm:px-0">
      <h1 className="font-display text-[28px] font-bold tracking-tight">Crear cuenta</h1>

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
          autoComplete="new-password"
          placeholder="Contraseña"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          className="rounded-pill border border-border-strong bg-panel px-4 py-2.5 text-sm text-text-primary outline-none"
        />
        <input
          type="password"
          required
          autoComplete="new-password"
          placeholder="Confirmar contraseña"
          value={passwordConfirm}
          onChange={(e) => setPasswordConfirm(e.target.value)}
          className="rounded-pill border border-border-strong bg-panel px-4 py-2.5 text-sm text-text-primary outline-none"
        />

        {mismatchError && <p className="text-sm text-loss">Las contraseñas no coinciden.</p>}
        {envelope && !signupSent && <p className="text-sm text-loss">{genericErrorMessage(envelope)}</p>}

        <button
          type="submit"
          disabled={signupMutation.isPending}
          className="rounded-pill bg-accent px-[18px] py-2.5 text-xs font-bold uppercase tracking-[0.03em] text-bg disabled:opacity-50"
        >
          {signupMutation.isPending ? 'Creando cuenta…' : 'Crear cuenta'}
        </button>
      </form>

      <GoogleLoginButton />

      <p className="text-sm text-text-secondary">
        ¿Ya tenés cuenta? <Link to="/login" className="text-accent">Iniciá sesión</Link>
      </p>
    </div>
  )
}
