param(
    [switch]$Bootstrap,
    [string]$ListenAddr = "127.0.0.1:8002",
    [string]$DatabaseName = "techdesk_k0",
    [int]$HealthTimeoutSec = 45
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$BeGoDir = Join-Path $RepoRoot "be-go"

$env:PATH = "C:\Program Files\Go\bin;$env:USERPROFILE\.encore\bin;$env:PATH"

foreach ($cmd in @("docker", "go", "encore")) {
    if (-not (Get-Command $cmd -ErrorAction SilentlyContinue)) {
        throw "Thiếu công cụ bắt buộc trong PATH: $cmd"
    }
}

Write-Host "[dev-go] Khởi động db + embedder (tái sử dụng image sẵn có)..." -ForegroundColor Cyan
Push-Location $RepoRoot
try {
    if ($Bootstrap) {
        docker compose up -d --build db embedder
    } else {
        docker compose up -d --no-build db embedder
    }
} finally {
    Pop-Location
}

$deadline = (Get-Date).AddSeconds($HealthTimeoutSec)
$embedOk = $false
while ((Get-Date) -lt $deadline) {
    try {
        $resp = Invoke-RestMethod -Uri "http://127.0.0.1:8001/health" -TimeoutSec 3
        if ($resp.status -eq "ok" -and $resp.dim -eq 384) {
            $embedOk = $true
            break
        }
    } catch {
        Start-Sleep -Milliseconds 750
    }
}
if (-not $embedOk) {
    throw "Embedder tại http://127.0.0.1:8001/health chưa sẵn sàng sau ${HealthTimeoutSec}s."
}

$env:TECHDESK_PROFILE = "spike"
$env:ALLOW_SPIKE_ROUTES = "true"
$env:LLM_MODE = "mock"
$env:DATABASE_URL = "postgresql://app:app@127.0.0.1:5433/$DatabaseName"
$env:EMBEDDER_URL = "http://127.0.0.1:8001"
if (-not $env:CORS_ORIGINS) {
    $env:CORS_ORIGINS = "http://localhost:3000"
}

Write-Host "[dev-go] Chạy Encore spike tại http://$ListenAddr (DB=$DatabaseName, LLM_MODE=mock)..." -ForegroundColor Green
Push-Location $BeGoDir
try {
    encore run --listen=$ListenAddr --browser=never
} finally {
    Pop-Location
}
