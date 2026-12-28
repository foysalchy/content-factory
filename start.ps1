# Starts Content Factory. The first run also creates .env with random passwords.
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

function New-Secret {
    $bytes = New-Object byte[] 24
    $random = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    $random.GetBytes($bytes)
    -join ($bytes | ForEach-Object { $_.ToString('x2') })
}

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Write-Host 'Docker Desktop is not installed. Get it from https://www.docker.com/products/docker-desktop/'
    exit 1
}

if (-not (Test-Path .env)) {
    Write-Host 'Where should videos be kept?'
    Write-Host 'Type a folder on a drive with enough space, for example D:\content-factory'
    $folder = (Read-Host 'Or press Enter to use Docker''s own storage').Trim().Trim('"')
    if ($folder) {
        $folder = (New-Item -ItemType Directory -Force -Path $folder).FullName -replace '\\', '/'
    }
    $lines = Get-Content .env.example | ForEach-Object {
        switch -Regex ($_) {
            '^(POSTGRES_PASSWORD|APP_DB_PASSWORD|S3_SECRET_KEY)=' { "$($Matches[1])=$(New-Secret)"; break }
            '^STORAGE_DIR=' { "STORAGE_DIR=$folder"; break }
            default { $_ }
        }
    }
    # Written without a byte order mark, which Docker Compose cannot read.
    [System.IO.File]::WriteAllLines((Join-Path $PSScriptRoot '.env'), [string[]]$lines)
}

docker compose up -d --build --wait
if ($LASTEXITCODE -ne 0) {
    Write-Host 'Content Factory did not start. Check that Docker Desktop is running, then try again.'
    exit 1
}

$port = 3000
$setting = Select-String -Path .env -Pattern '^WEB_PORT=(\d+)'
if ($setting) { $port = $setting.Matches[0].Groups[1].Value }
Write-Host "Content Factory is running at http://localhost:$port"
Start-Process "http://localhost:$port"
