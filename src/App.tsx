import { AppHeader } from './components/AppHeader'
import { AppRoutes } from './app/routes'

function App() {
  return (
    <div className="flex min-h-screen flex-col bg-bg font-body text-text-primary">
      <AppHeader />
      <main className="flex-1">
        <AppRoutes />
      </main>
    </div>
  )
}

export default App
