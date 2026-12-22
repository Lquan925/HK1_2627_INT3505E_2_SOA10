<#
.SYNOPSIS
    Chạy kiểm thử tải thực tế bằng Locust trên stack Waitress + PostgreSQL/pgvector + Stub AI (Windows PowerShell).

.EXAMPLE
    .\tests\load\run_load_tests.ps1 all
    .\tests\load\run_load_tests.ps1 normal
    .\tests\load\run_load_tests.ps1 high -RunTime 60s
    .\tests\load\run_load_tests.ps1 stress
    .\tests\load\run_load_tests.ps1 spike
    .\tests\load\run_load_tests.ps1 db-only
    .\tests\load\run_load_tests.ps1 down
#>

[CmdletBinding()]
param(
    [ValidateSet("all", "normal", "high", "stress", "spike", "db-only", "down")]
    [string]$Mode = "all",
    [string]$RunTime = "60s",
    [int]$CooldownSeconds = 5,
    [switch]$SkipBuild,
    [switch]$TeardownAfter
)

$ErrorActionPreference = "Stop"

$ProjectDir = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$ResultsDir = Join-Path $ProjectDir "docs\test-results\load"
$ComposeArgs = @(
    "-f", (Join-Path $ProjectDir "compose.yaml"),
    "-f", (Join-Path $ProjectDir "compose.load-test.yaml")
)

function Invoke-Compose {
    param(
        [string[]]$Arguments,
        [switch]$AllowLocustFailureExit
    )
    & docker compose @ComposeArgs @Arguments
    if ($AllowLocustFailureExit -and $LASTEXITCODE -eq 1) {
        Write-Host "[load-test] Lưu ý: kịch bản ghi nhận request lỗi (Locust exit=1), đã lưu đầy đủ báo cáo."
        return
    }
    if ($LASTEXITCODE -ne 0) {
        throw "docker compose thất bại với exit code $LASTEXITCODE"
    }
}

if ($Mode -eq "down") {
    Write-Host "[load-test] Dừng stack load test..."
    Invoke-Compose @("down")
    exit 0
}

function Ensure-StackReady {
    New-Item -ItemType Directory -Force -Path $ResultsDir | Out-Null
    $upArgs = @("up", "-d", "--wait")
    if (-not $SkipBuild) {
        $upArgs += "--build"
    }
    $upArgs += @("db", "stub-ai", "backend")

    Write-Host "[load-test] Khởi động PostgreSQL/pgvector + Stub AI + Waitress backend..."
    Invoke-Compose $upArgs

    Write-Host "[load-test] Áp dụng migration DB (flask db upgrade)..."
    Invoke-Compose @("exec", "-T", "backend", "flask", "--app", "wsgi:app", "db", "upgrade")
}

function Run-SteadyScenario {
    param(
        [string]$Name,
        [int]$Users,
        [int]$SpawnRate,
        [string]$Duration,
        [string]$Profile
    )

    Write-Host ""
    Write-Host "========================================================================"
    Write-Host "[load-test] Kịch bản: $Name | profile=$Profile | VU=$Users | rate=$SpawnRate/s | time=$Duration"
    Write-Host "========================================================================"

    Invoke-Compose -AllowLocustFailureExit @(
        "run", "--rm", "--no-deps",
        "-e", "LOAD_PROFILE=$Profile",
        "-e", "LOAD_SHAPE=",
        "-e", "LOAD_SCENARIO_NAME=$Name",
        "-e", "LOCUST_JSON_SUMMARY=/mnt/results/${Name}_summary.json",
        "locust",
        "--headless",
        "-f", "/mnt/locust/locustfile.py",
        "--host", "http://backend:8000",
        "-u", "$Users",
        "-r", "$SpawnRate",
        "-t", "$Duration",
        "--stop-timeout", "15",
        "--html", "/mnt/results/${Name}_report.html",
        "--csv", "/mnt/results/$Name",
        "--csv-full-history",
        "--only-summary"
    )

    Write-Host "[load-test] Đã xuất báo cáo: $ResultsDir\${Name}_report.html & ${Name}_summary.json"
}

function Run-SpikeScenario {
    $Name = "spike_10_to_100vu"
    Write-Host ""
    Write-Host "========================================================================"
    Write-Host "[load-test] Kịch bản: $Name | SpikeLoadShape (10 -> 100 -> 10 VU, 80s)"
    Write-Host "========================================================================"

    Invoke-Compose -AllowLocustFailureExit @(
        "run", "--rm", "--no-deps",
        "-e", "LOAD_PROFILE=full",
        "-e", "LOAD_SHAPE=spike",
        "-e", "LOAD_SCENARIO_NAME=$Name",
        "-e", "LOCUST_JSON_SUMMARY=/mnt/results/${Name}_summary.json",
        "locust",
        "--headless",
        "-f", "/mnt/locust/locustfile.py",
        "--host", "http://backend:8000",
        "--stop-timeout", "15",
        "--html", "/mnt/results/${Name}_report.html",
        "--csv", "/mnt/results/$Name",
        "--csv-full-history",
        "--only-summary"
    )

    Write-Host "[load-test] Đã xuất báo cáo: $ResultsDir\${Name}_report.html & ${Name}_summary.json"
}

function Wait-Cooldown {
    if ($CooldownSeconds -gt 0) {
        Write-Host "[load-test] Nghỉ ${CooldownSeconds}s trước kịch bản kế tiếp..."
        Start-Sleep -Seconds $CooldownSeconds
    }
}

Ensure-StackReady

switch ($Mode) {
    "all" {
        Run-SteadyScenario -Name "normal_10vu" -Users 10 -SpawnRate 2 -Duration $RunTime -Profile "full"
        Wait-Cooldown
        Run-SteadyScenario -Name "high_50vu" -Users 50 -SpawnRate 10 -Duration $RunTime -Profile "full"
        Wait-Cooldown
        Run-SteadyScenario -Name "stress_100vu" -Users 100 -SpawnRate 20 -Duration $RunTime -Profile "full"
        Wait-Cooldown
        Run-SpikeScenario
    }
    "normal" {
        Run-SteadyScenario -Name "normal_10vu" -Users 10 -SpawnRate 2 -Duration $RunTime -Profile "full"
    }
    "high" {
        Run-SteadyScenario -Name "high_50vu" -Users 50 -SpawnRate 10 -Duration $RunTime -Profile "full"
    }
    "stress" {
        Run-SteadyScenario -Name "stress_100vu" -Users 100 -SpawnRate 20 -Duration $RunTime -Profile "full"
    }
    "spike" {
        Run-SpikeScenario
    }
    "db-only" {
        Run-SteadyScenario -Name "db_only_50vu" -Users 50 -SpawnRate 10 -Duration $RunTime -Profile "db_only"
    }
}

if ($TeardownAfter) {
    Write-Host "[load-test] TeardownAfter -> dừng stack load test..."
    Invoke-Compose @("down")
}

Write-Host ""
Write-Host "[load-test] Hoàn tất. Toàn bộ báo cáo HTML/CSV/JSON nằm tại: $ResultsDir"
