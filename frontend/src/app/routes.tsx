import { Route, Routes } from 'react-router-dom'
import { LoginPage } from '../features/auth/LoginPage'
import { RegisterPage } from '../features/auth/RegisterPage'
import { VerifyEmailPage } from '../features/auth/VerifyEmailPage'
import { CalibracionPage } from '../features/calibracion/CalibracionPage'
import { EquipoPage } from '../features/equipo/EquipoPage'
import { HomePage } from '../features/home/HomePage'
import { PartidoPage } from '../features/partido/PartidoPage'
import { TablaPage } from '../features/tabla/TablaPage'
import { ValueBetsPage } from '../features/valuebets/ValueBetsPage'

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/" element={<HomePage />} />
      <Route path="/tabla/:leagueId" element={<TablaPage />} />
      <Route path="/equipo/:teamId" element={<EquipoPage />} />
      <Route path="/partido/:matchId" element={<PartidoPage />} />
      <Route path="/value-bets" element={<ValueBetsPage />} />
      <Route path="/calibracion" element={<CalibracionPage />} />
      <Route path="/login" element={<LoginPage />} />
      <Route path="/register" element={<RegisterPage />} />
      <Route path="/verify-email/:key" element={<VerifyEmailPage />} />
    </Routes>
  )
}
