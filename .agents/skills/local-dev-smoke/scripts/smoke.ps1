param(
    [string]$BaseUrl = "http://localhost:4000",
    [string]$Message = "tư vấn bàn phím cơ cho macbook"
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

$base = $BaseUrl.TrimEnd("/")

Write-Host "[1/2] Checking $base/health ..."
$healthRaw = curl.exe -s "$base/health"
if ($LASTEXITCODE -ne 0 -or -not $healthRaw) {
    Write-Error "Failed to reach $base/health"
    exit 1
}

try {
    $health = $healthRaw | ConvertFrom-Json
} catch {
    Write-Error "Invalid JSON from /health: $healthRaw"
    exit 1
}

Write-Host "Health: $healthRaw"
if ($health.status -ne "ok" -or $health.embedder -ne "ok") {
    Write-Error "Health check failed (expected status=ok and embedder=ok)."
    exit 1
}

$rand = Get-Random -Minimum 10000 -Maximum 99999
$payload = @{
    session_id = "smoke-$rand"
    message    = $Message
} | ConvertTo-Json -Compress

$tmpFile = Join-Path ([System.IO.Path]::GetTempPath()) "techdesk-smoke-$rand.json"
$utf8NoBom = New-Object System.Text.UTF8Encoding $false

try {
    [System.IO.File]::WriteAllText($tmpFile, $payload, $utf8NoBom)
    Write-Host "[2/2] Streaming $base/api/chat/stream ..."
    $sseLines = curl.exe -s -N -X POST "$base/api/chat/stream" `
        -H "Content-Type: application/json" `
        --data-binary "@$tmpFile"
    $curlCode = $LASTEXITCODE
} finally {
    if (Test-Path $tmpFile) {
        Remove-Item $tmpFile -Force
    }
}

$sseText = ($sseLines -join "`n")
if ($curlCode -ne 0) {
    Write-Error "curl.exe exited with code $curlCode"
    exit 1
}

$hasDone = $sseText -match "event:\s*done"
$hasError = $sseText -match "event:\s*error"

if (-not $hasDone -or $hasError) {
    Write-Host $sseText
    Write-Error "SSE smoke test failed (hasDone=$hasDone, hasError=$hasError)."
    exit 1
}

$msgLines = $sseLines | Where-Object { $_ -match '"sku"' -or $_ -match '"text"' }
if ($msgLines) {
    Write-Host "Result:"
    $msgLines | ForEach-Object { Write-Host $_ }
}

Write-Host "SMOKE PASS"
exit 0
