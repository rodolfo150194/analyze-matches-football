import { Route, Routes } from 'react-router-dom'

function HomePlaceholder() {
  return <div>Home page (Batch C)</div>
}

function TablaPlaceholder() {
  return <div>Tabla page (Batch C)</div>
}

function EquipoPlaceholder() {
  return <div>Equipo page (Batch C)</div>
}

function PartidoPlaceholder() {
  return <div>Partido page (Batch C)</div>
}

function CalendarioPlaceholder() {
  return <div>Calendario page (Batch C)</div>
}

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/" element={<HomePlaceholder />} />
      <Route path="/tabla/:leagueId" element={<TablaPlaceholder />} />
      <Route path="/equipo/:teamId" element={<EquipoPlaceholder />} />
      <Route path="/partido/:matchId" element={<PartidoPlaceholder />} />
      <Route path="/calendario" element={<CalendarioPlaceholder />} />
    </Routes>
  )
}
