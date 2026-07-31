$proc = Start-Process -FilePath 'powershell' `
  -ArgumentList '-NoProfile','-ExecutionPolicy','Bypass','-File','D:\Programacion\Proyectos\futbol_apuestas\football_django\backend\sync_up_to_date_worker.ps1' `
  -WorkingDirectory 'D:\Programacion\Proyectos\futbol_apuestas\football_django\backend' `
  -RedirectStandardOutput 'D:\Programacion\Proyectos\futbol_apuestas\football_django\backend\sync_up_to_date.log' `
  -RedirectStandardError 'D:\Programacion\Proyectos\futbol_apuestas\football_django\backend\sync_up_to_date.err.log' `
  -WindowStyle Hidden -PassThru
Write-Output $proc.Id
