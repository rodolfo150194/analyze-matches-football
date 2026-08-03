export interface AuthFlow {
  id: string
  is_pending?: boolean
  providers?: string[]
}

export interface AuthUser {
  id: number
  email: string
  username: string
  display: string
  has_usable_password: boolean
}

export interface AuthFieldError {
  message: string
  code: string
  param?: string
}

export interface AuthEnvelope {
  status: number
  data?: {
    user?: AuthUser
    flows?: AuthFlow[]
  }
  // Absent on bare validation-error responses (e.g. an invalid verify-email
  // key) — only present on genuine auth-state responses.
  meta?: {
    is_authenticated: boolean
    session_token?: string
  }
  errors?: AuthFieldError[]
}
