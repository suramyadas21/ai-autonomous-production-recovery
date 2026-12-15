@echo off
REM Start all four platform services for SME 2026 demo
REM Run this from the project root: demo\start_services.cmd
REM Each service starts in its own window

set ROOT=D:\ai-production-recovery-greenfield

REM Set demo environment
set DATABASE_URL=sqlite+aiosqlite:///./demo/sme-demo.db
set AI_PROVIDER=mock
set DEMO_INVESTIGATION_OUTPUT_FILE=%ROOT%\demo\sample-react-app\investigation-findings.json
set DEMO_PATCH_FIXED_FILE=%ROOT%\demo\sample-react-app\src\lib\dashboard-data-fixed.mjs
set DEMO_PATCH_TARGET_PATH=src/lib/dashboard-data.mjs
if not defined CORE_API_TEST_OPERATOR_KEY set CORE_API_TEST_OPERATOR_KEY=test-operator-key-sme-2026-demo
if not defined CORE_API_TEST_ADMIN_KEY set CORE_API_TEST_ADMIN_KEY=test-admin-key-sme-2026-demo
if not defined AI_INVESTIGATION_TEST_OPERATOR_KEY set AI_INVESTIGATION_TEST_OPERATOR_KEY=test-operator-key-sme-2026-demo
if not defined CORE_API_KEY_RECOVERY_ORCHESTRATOR set CORE_API_KEY_RECOVERY_ORCHESTRATOR=orchestrator-to-core-api-key:operator
if not defined AI_INVESTIGATION_KEY_RECOVERY_ORCHESTRATOR set AI_INVESTIGATION_KEY_RECOVERY_ORCHESTRATOR=orchestrator-to-ai-key
if not defined RECOVERY_ORCHESTRATOR_DISPATCH_KEY set RECOVERY_ORCHESTRATOR_DISPATCH_KEY=dispatch-key-demo
if not defined PATCH_VALIDATION_KEY_RECOVERY_ORCHESTRATOR set PATCH_VALIDATION_KEY_RECOVERY_ORCHESTRATOR=orchestrator-to-patch-key
if not defined AI_INVESTIGATION_KEY_PATCH_VALIDATION set AI_INVESTIGATION_KEY_PATCH_VALIDATION=patch-to-ai-key

echo Starting Core API (port 8000)...
%ROOT%\.venv\Scripts\python.exe demo\run_sme_demo.py --print-core-api-launcher-auth-fingerprint
%ROOT%\.venv\Scripts\python.exe demo\run_sme_demo.py --print-dispatch-key-fingerprint
start "Core API" cmd /k "cd /d %ROOT% && set DATABASE_URL=%DATABASE_URL% && set AI_PROVIDER=%AI_PROVIDER% && set CORE_API_TEST_ADMIN_KEY=%CORE_API_TEST_ADMIN_KEY% && %ROOT%\.venv\Scripts\python.exe demo\run_sme_demo.py --print-core-api-auth-fingerprint && %ROOT%\.venv\Scripts\python.exe -m uvicorn core_api.main:app --port 8000 --app-dir services/core-api/src"

timeout /t 2 /nobreak >nul

echo Starting Recovery Orchestrator (port 8001)...
start "Orchestrator" cmd /k "cd /d %ROOT% && set DATABASE_URL=%DATABASE_URL% && set AI_PROVIDER=%AI_PROVIDER% && %ROOT%\.venv\Scripts\python.exe -m uvicorn recovery_orchestrator.main:app --port 8001 --app-dir services/recovery-orchestrator/src"

timeout /t 2 /nobreak >nul

echo Starting AI Investigation (port 8002)...
%ROOT%\.venv\Scripts\python.exe demo\run_sme_demo.py --print-ai-service-key-fingerprint
%ROOT%\.venv\Scripts\python.exe demo\run_sme_demo.py --print-ai-patch-key-fingerprint
start "AI Investigation" cmd /k "cd /d %ROOT% && set DATABASE_URL=%DATABASE_URL% && set AI_PROVIDER=%AI_PROVIDER% && set DEMO_INVESTIGATION_OUTPUT_FILE=%DEMO_INVESTIGATION_OUTPUT_FILE% && %ROOT%\.venv\Scripts\python.exe demo\run_sme_demo.py --print-ai-service-key-fingerprint && %ROOT%\.venv\Scripts\python.exe demo\run_sme_demo.py --print-ai-patch-key-fingerprint && %ROOT%\.venv\Scripts\python.exe -m uvicorn ai_investigation.main:app --port 8002 --app-dir services/ai-investigation/src"

timeout /t 2 /nobreak >nul

echo Starting Patch Validation (port 8003)...
%ROOT%\.venv\Scripts\python.exe demo\run_sme_demo.py --print-patch-service-key-fingerprint
start "Patch Validation" cmd /k "cd /d %ROOT% && set DATABASE_URL=%DATABASE_URL% && set AI_PROVIDER=%AI_PROVIDER% && set DEMO_PATCH_FIXED_FILE=%DEMO_PATCH_FIXED_FILE% && set DEMO_PATCH_TARGET_PATH=%DEMO_PATCH_TARGET_PATH% && %ROOT%\.venv\Scripts\python.exe demo\run_sme_demo.py --print-patch-service-key-fingerprint && %ROOT%\.venv\Scripts\python.exe -m uvicorn patch_validation.main:app --port 8003 --app-dir services/patch-validation/src"

echo.
echo All services started in separate windows.
echo Wait 5 seconds for services to initialize, then run:
echo   python demo\run_sme_demo.py
