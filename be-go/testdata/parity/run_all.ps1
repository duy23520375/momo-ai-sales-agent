# Chạy toàn bộ bộ đối chiếu Python ↔ Go (K2–K6) trên DB test.
# Điều kiện: Python baseline ở 127.0.0.1:8012 và Go ở 127.0.0.1:8002 cùng trỏ DB test, cùng
# AUTH_SECRET/OWNER_PASSWORD/PAYMENT_WEBHOOK_API_KEY/APPROVAL_WEBHOOK_API_KEY, LLM_MODE=mock,
# ALLOW_PAYMENT_SIMULATION=true; riêng Go cần thêm TECHDESK_PROFILE=spike và ALLOW_SPIKE_ROUTES=true để mở
# /api/_spike/* cho các bộ RAG, K4 và chốt đơn (xem docs/migration/K2-K6-port.md). Các kịch bản ghi dữ liệu:
# KHÔNG chạy trên DB thật.
param([string]$DatabaseName = "techdesk_k0")
$ErrorActionPreference = "Stop"
$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..\..")
$env:PYTHONIOENCODING = "utf-8"
$env:PYTHONPATH = "."
$env:DATABASE_URL = "postgresql+asyncpg://app:app@127.0.0.1:5433/$DatabaseName"
$env:EMBEDDER_URL = "http://127.0.0.1:8001"
$env:LLM_MODE = "mock"
$parity = Join-Path $RepoRoot "be-go\testdata\parity"
$failed = @()
Push-Location (Join-Path $RepoRoot "be")
try {
    $steps = @(
        @("k2 catalog HTTP", @("uv", "run", "python", "$parity\http_parity.py", "$parity\cases\k2_catalog.json")),
        @("k2 RAG top-k", @("uv", "run", "python", "$parity\rag_parity.py")),
        @("k3 auth lỗi", @("uv", "run", "python", "$parity\http_parity.py", "$parity\cases\k3_auth.json")),
        @("k3 auth chéo runtime", @("uv", "run", "python", "$parity\auth_scenario.py")),
        @("k3 upload", @("uv", "run", "python", "$parity\upload_scenario.py", "data\test_images")),
        @("k4 đơn/thanh toán/duyệt", @("uv", "run", "python", "$parity\k4_scenario.py")),
        @("k5 chat mock", @("uv", "run", "python", "$parity\chat_scenario.py")),
        @("k5 chốt đơn 2 bước", @("uv", "run", "python", "$parity\checkout_scenario.py")),
        @("k6 admin", @("uv", "run", "python", "$parity\admin_scenario.py"))
    )
    foreach ($s in $steps) {
        Write-Host "== $($s[0])" -ForegroundColor Cyan
        $cmd = $s[1]
        & $cmd[0] $cmd[1..($cmd.Length - 1)] | Select-Object -Last 1
        if ($LASTEXITCODE -ne 0) { $failed += $s[0] }
    }
} finally {
    Pop-Location
}
Write-Host "== FE client + SSE" -ForegroundColor Cyan
node (Join-Path $RepoRoot "be-go\testdata\fe_client_parity.mjs") (Join-Path $RepoRoot "fe") http://127.0.0.1:8002 | Select-Object -Last 1
if ($LASTEXITCODE -ne 0) { $failed += "fe client" }
node (Join-Path $RepoRoot "be-go\testdata\fe_sse_parity.mjs") (Join-Path $RepoRoot "fe") http://127.0.0.1:8002 | Select-Object -Last 3
if ($LASTEXITCODE -ne 0) { $failed += "fe sse" }
if ($failed.Count -gt 0) { Write-Host "FAIL: $($failed -join ', ')" -ForegroundColor Red; exit 1 }
Write-Host "Tất cả bộ đối chiếu PASS" -ForegroundColor Green
