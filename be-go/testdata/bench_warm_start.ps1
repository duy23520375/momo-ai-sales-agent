# Đo vòng dev ấm (§14): từ lúc gọi `encore run` tới khi /health có status=ok (DB + Embedder ok).
# Điều kiện: DB và Embedder đang chạy (docker compose up -d --no-build db embedder), cache build Go có sẵn.
param(
    [int]$Runs = 10,
    [string]$ListenAddr = "127.0.0.1:8002",
    [string]$DatabaseName = "techdesk_k0"
)
$ErrorActionPreference = "Stop"
$BeGoDir = Split-Path -Parent $PSScriptRoot
$env:PATH = "C:\Program Files\Go\bin;$env:USERPROFILE\.encore\bin;$env:PATH"
$env:TECHDESK_PROFILE = "spike"
$env:ALLOW_SPIKE_ROUTES = "true"
$env:LLM_MODE = "mock"
$env:DATABASE_URL = "postgresql://app:app@127.0.0.1:5433/$DatabaseName"
$env:EMBEDDER_URL = "http://127.0.0.1:8001"
$healthUrl = "http://$ListenAddr/health"

$results = @()
for ($i = 1; $i -le $Runs; $i++) {
    $sw = [Diagnostics.Stopwatch]::StartNew()
    $proc = Start-Process -FilePath "encore" -ArgumentList @("run", "--listen=$ListenAddr", "--browser=never", "--redact") `
        -WorkingDirectory $BeGoDir -PassThru -WindowStyle Hidden
    $ok = $false
    while ($sw.Elapsed.TotalSeconds -lt 120) {
        try {
            $h = Invoke-RestMethod -Uri $healthUrl -TimeoutSec 2
            if ($h.status -eq "ok") { $ok = $true; break }
        } catch { }
        Start-Sleep -Milliseconds 200
    }
    $elapsed = [math]::Round($sw.Elapsed.TotalSeconds, 2)
    & taskkill /PID $proc.Id /T /F | Out-Null
    while ($true) {
        try { Invoke-RestMethod -Uri $healthUrl -TimeoutSec 1 | Out-Null; Start-Sleep -Milliseconds 300 } catch { break }
    }
    $results += [pscustomobject]@{ Run = $i; Seconds = $elapsed; HealthOk = $ok }
    Start-Sleep -Seconds 1
}
$results | Format-Table -AutoSize | Out-String | Write-Host
$sorted = $results.Seconds | Sort-Object
$median = ($sorted[4] + $sorted[5]) / 2
Write-Host ("trung vị={0}s  max(p95 với 10 mẫu)={1}s  min={2}s  tất cả health ok={3}" -f $median, $sorted[-1], $sorted[0], (-not ($results.HealthOk -contains $false)))
