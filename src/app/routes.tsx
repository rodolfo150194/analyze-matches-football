import { Route, Routes } from 'react-router-dom'
import { CalendarioPage } from '../features/calendario/CalendarioPage'
import { EquipoPage } from '../features/equipo/EquipoPage'
import { HomePage } from '../features/home/HomePage'
import { PartidoPage } from '../features/partido/PartidoPage'
import { TablaPage } from '../features/tabla/TablaPage'

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/" element={<HomePage />} />
      <Route path="/tabla/:leagueId" element={<TablaPage />} />
      <Route path="/equipo/:teamId" element={<EquipoPage />} />
      <Route path="/partido/:matchId" element={<PartidoPage />} />
      <Route path="/calendario" element={<CalendarioPage />} />
    </Routes>
  )
}
