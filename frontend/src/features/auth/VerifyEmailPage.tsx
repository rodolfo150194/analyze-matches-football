import { Link, useParams } from 'react-router-dom'
import { useVerifyEmailQuery } from '../../api/auth/queries'
import { hasPendingFlow } from './errors'

export function VerifyEmailPage() {
  const { key } = useParams<{ key: string }>()
  const verifyQuery = useVerifyEmailQuery(key)

  const envelope = verifyQuery.data
  const verified = Boolean(envelope) && !hasPendingFlow(envelope, 'verify_email')

  return (
    <div className="mx-auto flex max-w-sm flex-col gap-4 px-6 py-14 text-center sm:px-0">
      {verifyQuery.isPending && <p className="text-sm text-text-secondary">Verificando tu correo…</p>}

      {verifyQuery.isError && (
        <p className="text-sm text-loss">No se pudo verificar el correo. Probá de nuevo.</p>
      )}

      {envelope && verified && (
        <>
          <h1 className="font-display text-[28px] font-bold tracking-tight">Correo verificado</h1>
          <p className="text-sm text-text-secondary">Ya podés iniciar sesión con tu cuenta.</p>
        </>
      )}

      {envelope && !verified && (
        <>
          <h1 className="font-display text-[28px] font-bold tracking-tight">Enlace inválido</h1>
          <p className="text-sm text-text-secondary">
            El enlace de verificación no es válido o ya expiró.
          </p>
        </>
      )}

      <Link to="/login" className="text-sm text-accent">
        Ir a iniciar sesión
      </Link>
    </div>
  )
}
