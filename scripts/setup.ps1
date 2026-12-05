# Creates .env from .env.example with freshly generated local secrets. Safe to re-run: existing values are kept.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$envFile = Join-Path $root '.env'
if (-not (Test-Path $envFile)) { Copy-Item (Join-Path $root '.env.example') $envFile }

function New-Secret([int]$bytes) {
	$buffer = New-Object byte[] $bytes
	[System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($buffer)
	return $buffer
}
$lines = Get-Content $envFile
$changed = $false
$lines = $lines | ForEach-Object {
	if ($_ -match '^YUNA_LOCAL_TOKEN=\s*$') { $changed = $true; 'YUNA_LOCAL_TOKEN=' + (-join ((New-Secret 32) | ForEach-Object { $_.ToString('x2') })) }
	elseif ($_ -match '^YUNA_DATA_KEY=\s*$') { $changed = $true; 'YUNA_DATA_KEY=' + ([Convert]::ToBase64String((New-Secret 32)).Replace('+', '-').Replace('/', '_')) }
	else { $_ }
}
if ($changed) { [System.IO.File]::WriteAllLines($envFile, $lines) ; Write-Host 'Generated local secrets in .env' }
else { Write-Host '.env already has local secrets' }
