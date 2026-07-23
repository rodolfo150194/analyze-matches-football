import { Route, Routes } from 'react-router-dom'
import { EquipoPage } from '../features/equipo/EquipoPage'
import { HomePage } from '../features/home/HomePage'
import { PartidoPage } from '../features/partido/PartidoPage'
import { TablaPage } from '../features/tabla/TablaPage'

function CalendarioPlaceholder() {
  return <div>Calendario page (Batch C)</div>
}

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/" element={<HomePage />} />
      <Route path="/tabla/:leagueId" element={<TablaPage />} />
      <Route path="/equipo/:teamId" element={<EquipoPage />} />
      <Route path="/partido/:matchId" element={<PartidoPage />} />
      <Route path="/calendario" element={<CalendarioPlaceholder />} />
    </Routes>
  )
}
