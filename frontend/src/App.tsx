import { AppRoutes } from './app/routes'

function App() {
  return (
    <div className="flex min-h-screen flex-col bg-bg font-body text-text-primary">
      <header className="px-6 py-4">
        <h1 className="font-display text-2xl font-bold">
          OnsideStats<span className="text-accent">.</span>
        </h1>
      </header>
      <main className="flex-1">
        <AppRoutes />
      </main>
    </div>
  )
}

export default App
