@echo off
REM Start the SME backend services and Vite dashboard from one shared environment.
REM Run once from PowerShell or cmd.exe; this preserves inherited operator credentials.
set ROOT=D:\ai-production-recovery-greenfield

call "%ROOT%\demo\start_services_testenv.cmd"

echo Starting Dashboard (port 5173)...
start "SME Dashboard" cmd /k "cd /d %ROOT%\frontend && npm run dev"

echo.
echo Backend services and dashboard started in separate windows.
