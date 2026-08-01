$root = $PSScriptRoot
$venvPython = "$root\..\futbol_venv\Scripts\python.exe"

$backend = Start-Process -FilePath $venvPython `
  -ArgumentList 'manage.py', 'runserver' `
  -WorkingDirectory "$root\backend" `
  -RedirectStandardOutput "$root\backend\_dev_backend.log" `
  -RedirectStandardError "$root\backend\_dev_backend.err.log" `
  -WindowStyle Hidden -PassThru
$backend.Id | Out-File "$root\backend\_dev_backend.pid"

$frontend = Start-Process -FilePath 'npm.cmd' `
  -ArgumentList 'run', 'dev', '--', '--host' `
  -WorkingDirectory "$root\frontend" `
  -RedirectStandardOutput "$root\frontend\_dev_frontend.log" `
  -RedirectStandardError "$root\frontend\_dev_frontend.err.log" `
  -WindowStyle Hidden -PassThru
$frontend.Id | Out-File "$root\frontend\_dev_frontend.pid"

Write-Output "Backend  (PID $($backend.Id))  -> http://127.0.0.1:8000/  (logs: backend/_dev_backend.log)"
Write-Output "Frontend (PID $($frontend.Id)) -> revisa frontend/_dev_frontend.log para la URL (normalmente http://localhost:5173/)"
