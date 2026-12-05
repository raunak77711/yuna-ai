# Starts the managed Yuna browser without the desktop app (the app does this itself from its tray menu).
# A separate, clearly named profile: never your personal Chrome profile. DevTools listens on loopback only.
param([string]$Url = 'http://localhost:8088/college/apply', [int]$Port = 9333)
$candidates = @("$env:ProgramFiles\Google\Chrome\Application\chrome.exe", "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe", "$env:LocalAppData\Google\Chrome\Application\chrome.exe", "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe")
$exe = $candidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $exe) { throw 'Chrome or Edge not found' }
$profileDir = Join-Path $env:APPDATA 'Yuna\Yuna Managed Browser'
New-Item -ItemType Directory -Force $profileDir | Out-Null
Start-Process $exe -ArgumentList @("--remote-debugging-port=$Port", "--remote-debugging-address=127.0.0.1", "--user-data-dir=`"$profileDir`"", '--no-first-run', '--no-default-browser-check', '--disable-features=Translate', '--disable-backgrounding-occluded-windows', $Url)
# --disable-backgrounding-occluded-windows: a window merely covered by other windows (e.g. Yuna's capsule, VS Code)
# keeps rendering, so Yuna can still click in it. A minimised window still can't be clicked; Yuna says so and waits.
Write-Host "Yuna browser started ($exe) with profile $profileDir"
