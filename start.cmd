@echo off
setlocal
cd /d "%~dp0"

where docker >nul 2>nul
if errorlevel 1 (
  echo Docker Desktop is not installed. Get it from https://www.docker.com/products/docker-desktop/
  goto end
)

if exist .env goto run
docker compose -f setup.yaml run --rm setup
if errorlevel 1 goto failed

:run
docker compose up -d --build --wait
if errorlevel 1 goto failed

set PORT=3000
for /f "tokens=2 delims==" %%p in ('findstr /b "WEB_PORT=" .env') do set PORT=%%p
echo Content Factory is running at http://localhost:%PORT%
start "" "http://localhost:%PORT%"
goto end

:failed
echo Content Factory did not start. Check that Docker Desktop is running, then try again.

:end
pause
