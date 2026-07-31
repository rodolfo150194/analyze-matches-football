$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHONUTF8 = '1'
Set-Location 'D:\Programacion\Proyectos\futbol_apuestas\football_django\backend'

Write-Output "=== sync_scheduled --season 2025 ($(Get-Date)) ==="
py -3.13 manage.py sync_scheduled --season 2025

Write-Output "=== sync_scheduled --season 2026 ($(Get-Date)) ==="
py -3.13 manage.py sync_scheduled --season 2026

Write-Output "=== complement_sofascore --seasons 2025,2026 ($(Get-Date)) ==="
py -3.13 manage.py complement_sofascore --seasons 2025,2026

Write-Output "=== DONE ($(Get-Date)) ==="
