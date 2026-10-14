# Minimal static server for the 3D-Me site. Listens on 127.0.0.1:8080 only
# and serves only site\index.html (anything else returns 404).
$ErrorActionPreference = 'Stop'
$page = Join-Path $PSScriptRoot 'site\index.html'
$listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, 8080)
$listener.Start()
Write-Host "Serving $page at http://127.0.0.1:8080  (close this window to stop)"
while ($true) {
  $client = $listener.AcceptTcpClient()
  try {
    $client.ReceiveTimeout = 5000
    $stream = $client.GetStream()
    $reader = [System.IO.StreamReader]::new($stream, [System.Text.Encoding]::ASCII, $false, 4096, $true)
    $line = $reader.ReadLine()
    while ($true) { $h = $reader.ReadLine(); if ($h -eq $null -or $h -eq '') { break } }
    if ($line -match '^(GET|HEAD) /(index\.html)?(\?\S*)? HTTP') {
      $code = '200 OK'; $type = 'text/html; charset=utf-8'
      $body = [System.IO.File]::ReadAllBytes($page)
    } else {
      $code = '404 Not Found'; $type = 'text/plain; charset=utf-8'
      $body = [System.Text.Encoding]::UTF8.GetBytes('Not found')
    }
    $hdr = "HTTP/1.1 $code`r`nContent-Type: $type`r`nContent-Length: $($body.Length)`r`nCache-Control: no-cache`r`nConnection: close`r`n`r`n"
    $hb = [System.Text.Encoding]::ASCII.GetBytes($hdr)
    $stream.Write($hb, 0, $hb.Length)
    if ($line -notmatch '^HEAD') { $stream.Write($body, 0, $body.Length) }
    $stream.Flush()
    Write-Host "$(Get-Date -Format HH:mm:ss) $code  $line"
  } catch { Write-Host "error: $_" } finally { $client.Close() }
}
