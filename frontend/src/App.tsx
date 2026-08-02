import { AppHeader } from './components/AppHeader'
import { AppRoutes } from './app/routes'
import { SyncDock } from './features/sync/SyncDock'
import { SyncJobProvider } from './features/sync/SyncJobContext'

function App() {
  return (
    <SyncJobProvider>
      <div className="flex min-h-screen flex-col bg-bg font-body text-text-primary">
        <AppHeader />
        <main className="flex-1">
          <AppRoutes />
        </main>
      </div>
      <SyncDock />
    </SyncJobProvider>
  )
}

export default App
