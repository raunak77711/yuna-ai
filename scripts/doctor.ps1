# Diagnostic: is every piece of Yuna reachable? Prints status only, never secret values.
$root = Split-Path -Parent $PSScriptRoot
$token = (Get-Content (Join-Path $root '.env') | Where-Object { $_ -match '^YUNA_LOCAL_TOKEN=' }) -replace '^YUNA_LOCAL_TOKEN=', ''
try {
	$d = Invoke-RestMethod -Uri 'http://127.0.0.1:8765/v1/diagnostics' -Headers @{ Authorization = "Bearer $token" } -TimeoutSec 5
	Write-Host ("agent    : ok (session {0})" -f $d.agent.session_id)
	Write-Host ("stt      : {0} command={1} ({2}ms load) wake={3} ({4}ms load) window={5}s" -f $(if ($d.stt.ok) { 'ok' } else { 'warming up / down' }), $d.stt.model, $d.stt.load_ms, $d.stt.wake_model, $d.stt.wake_load_ms, $d.stt.chunk_seconds)
	Write-Host ("browser  : {0}" -f $(if ($d.browser.connected) { "connected ($($d.browser.browser))" } else { "not running - start it from the Yuna tray menu or scripts/start-browser.ps1" }))
	Write-Host ("gemini   : {0}" -f $(if ($d.mode -eq 'local') { 'not used (Local only: nothing is sent to Google)' } elseif (-not $d.gemini.configured) { 'not configured' } elseif ($d.gemini.ok) { "ok key=$($d.gemini.key) (of $($d.gemini.keys_configured)) reasoning=$($d.gemini.reasoning_model) thinking=$($d.gemini.thinking) live=$($d.gemini.live_model) vision=$($d.gemini.vision_model)" } elseif (-not $d.gemini.checked) { 'checking...' } else { "error: $($d.gemini.detail)" }))
	$ai = $d.ai
	if ($ai) {
		$roles = ($ai.roles.PSObject.Properties | ForEach-Object { "{0}={1}:{2}{3}" -f $_.Name, $_.Value.provider, $_.Value.model, $(if ($_.Value.ready) { '' } else { ' (not ready)' }) }) -join ' '
		Write-Host ("ai       : ollama {0}; {1}" -f $(if ($ai.ollama.ok) { "ok v$($ai.ollama.version), $($ai.ollama.installed.Count) models" } else { 'not reachable' }), $roles)
	}
	Write-Host ("mode     : {0}; profile encryption: {1}; allowed: {2}" -f $d.mode, $d.data_encryption, ($d.allowed_domains -join ', '))
} catch { Write-Host "agent    : unreachable on 127.0.0.1:8765 ($($_.Exception.Message))" }
try { $null = Invoke-WebRequest -UseBasicParsing 'http://127.0.0.1:8088/health' -TimeoutSec 3; Write-Host 'fixtures : ok (http://localhost:8088)' } catch { Write-Host 'fixtures : unreachable' }
try { $null = Invoke-WebRequest -UseBasicParsing 'http://127.0.0.1:8089/preview.html' -TimeoutSec 3; Write-Host 'preview  : ok (http://localhost:8089, UI with mock data)' } catch { Write-Host 'preview  : unreachable' }
