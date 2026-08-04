$root = $PSScriptRoot
$venvPython = "$root\..\futbol_venv\Scripts\python.exe"

# Aplicar migraciones pendientes antes de levantar el backend, para que la BD
# local quede siempre al día (evita 500 tipo "no such column" al abrir la app).
Write-Output "Aplicando migraciones de Django..."
$migrate = Start-Process -FilePath $venvPython `
  -ArgumentList 'manage.py', 'migrate' `
  -WorkingDirectory "$root\backend" `
  -Wait -PassThru -NoNewWindow
if ($migrate.ExitCode -ne 0) {
    Write-Error "Fallaron las migraciones (codigo $($migrate.ExitCode)). No se inicia el backend."
    exit 1
}

# Cada servidor abre su propia ventana de consola con los logs en vivo:
# - Backend:  "manage.py runserver"  -> http://127.0.0.1:8000/
# - Frontend: "pnpm run dev -- --host" -> http://localhost:5173/
$backend = Start-Process -FilePath $venvPython `
  -ArgumentList 'manage.py', 'runserver' `
  -WorkingDirectory "$root\backend" `
  -PassThru
$backend.Id | Out-File "$root\backend\_dev_backend.pid"

$frontend = Start-Process -FilePath 'pnpm.cmd' `
  -ArgumentList 'run', 'dev', '--', '--host' `
  -WorkingDirectory "$root\frontend" `
  -PassThru
$frontend.Id | Out-File "$root\frontend\_dev_frontend.pid"

Write-Output "Backend  (PID $($backend.Id))  -> http://127.0.0.1:8000/  (logs en su ventana 'manage.py runserver')"
Write-Output "Frontend (PID $($frontend.Id)) -> http://localhost:5173/  (logs en su ventana 'pnpm run dev')"
Write-Output "Cierra cada ventana de servidor para detenerlo."
