# Production deploy of the Yuna backend stack on this machine: build, (re)start, wait for health, print diagnostics.
# Run after every change:  powershell -ExecutionPolicy Bypass -File scripts/deploy.ps1
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
# Some terminals pass the folder as c:\... ; Docker's builder then thinks the project's own Dockerfiles are outside it.
$root = $root.Substring(0, 1).ToUpperInvariant() + $root.Substring(1)
Push-Location $root
try {
	& (Join-Path $PSScriptRoot 'setup.ps1')
	$started = Get-Date
	docker compose up -d --build --remove-orphans --wait --wait-timeout 180
	if ($LASTEXITCODE -ne 0) { throw "docker compose up failed ($LASTEXITCODE)" }
	Write-Host ("Stack healthy in {0:n1}s" -f ((Get-Date) - $started).TotalSeconds)
	docker compose ps --format 'table {{.Service}}\t{{.Status}}\t{{.Ports}}'
	& (Join-Path $PSScriptRoot 'doctor.ps1')
} finally { Pop-Location }
