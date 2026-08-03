import { GoogleLogin } from '@react-oauth/google'
import { useNavigate } from 'react-router-dom'
import { useGoogleLoginMutation } from '../../api/auth/queries'

const GOOGLE_CLIENT_ID = import.meta.env.VITE_GOOGLE_CLIENT_ID as string | undefined

export function GoogleLoginButton() {
  const navigate = useNavigate()
  const googleLogin = useGoogleLoginMutation(GOOGLE_CLIENT_ID ?? '')

  if (!GOOGLE_CLIENT_ID) return null

  return (
    <GoogleLogin
      onSuccess={(credentialResponse) => {
        if (!credentialResponse.credential) return
        googleLogin.mutate(credentialResponse.credential, {
          onSuccess: (envelope) => {
            if (envelope.meta?.is_authenticated) navigate('/')
          },
        })
      }}
      onError={() => {
        // Google's own widget already shows a "try again" state in this case.
      }}
    />
  )
}
