"""
Demo startup script — starts the Core API with SQLite.
Writes startup log to demo_startup.txt, then runs live HTTP checks.

Environment: sets DATABASE_URL and CORE_API_TEST_OPERATOR_KEY before import.
Does not modify any project files.
"""
import os, sys, pathlib, time, subprocess, json

ROOT = pathlib.Path(__file__).parent

# Set up PYTHONPATH and demo environment before importing anything
for p in [
    str(ROOT / "shared" / "src"),
    str(ROOT / "services" / "core-api" / "src"),
    str(ROOT / "services" / "recovery-orchestrator" / "src"),
    str(ROOT / "services" / "ai-investigation" / "src"),
    str(ROOT / "services" / "patch-validation" / "src"),
]:
    if p not in sys.path:
        sys.path.insert(0, p)

os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{ROOT}/demo.db"
os.environ["CORE_API_TEST_OPERATOR_KEY"] = "demo-operator-key"
os.environ["CORE_API_TEST_ADMIN_KEY"] = "demo-admin-key"

LOG = ROOT / "demo_startup.txt"
lines = []

def log(msg):
    lines.append(msg)

log("=" * 60)
log("CORE API DEMO STARTUP — SQLite mode")
log(f"DATABASE_URL: {os.environ['DATABASE_URL']}")
log("=" * 60)

# ── Start the server as a subprocess ──────────────────────────────────────
env = os.environ.copy()
env["PYTHONPATH"] = os.pathsep.join([
    str(ROOT / "shared" / "src"),
    str(ROOT / "services" / "core-api" / "src"),
    str(ROOT / "services" / "recovery-orchestrator" / "src"),
    str(ROOT / "services" / "ai-investigation" / "src"),
    str(ROOT / "services" / "patch-validation" / "src"),
])

server = subprocess.Popen(
    [sys.executable, "-m", "uvicorn", "core_api.main:app",
     "--host", "127.0.0.1", "--port", "8000", "--log-level", "warning"],
    cwd=str(ROOT),
    env=env,
    stdout=subprocess.PIPE,
    stderr=subprocess.PIPE,
    text=True,
)

log(f"\nServer PID: {server.pid}")
log("Waiting for startup (3 seconds)...")
time.sleep(3)

# Check if the process died early
if server.poll() is not None:
    log(f"SERVER FAILED TO START (exit code {server.returncode})")
    out, err = server.communicate()
    log(f"stdout: {out[:500]}")
    log(f"stderr: {err[:500]}")
    LOG.write_text("\n".join(lines), encoding="utf-8")
    sys.exit(1)

log("Server appears to be running.\n")

# ── Run live HTTP checks ───────────────────────────────────────────────────
import urllib.request, urllib.error

BASE_URL = "http://127.0.0.1:8000"
HEADERS_PUBLIC = {}
HEADERS_OPERATOR = {"Authorization": "Bearer demo-operator-key"}

def http_get(path, headers=None):
    req = urllib.request.Request(f"{BASE_URL}{path}", headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            body = resp.read().decode()
            return resp.status, json.loads(body)
    except urllib.error.HTTPError as e:
        body = e.read().decode()
        try:
            return e.code, json.loads(body)
        except Exception:
            return e.code, body
    except Exception as ex:
        return -1, str(ex)

def http_post(path, data, headers=None):
    payload = json.dumps(data).encode()
    all_headers = {"Content-Type": "application/json"}
    if headers:
        all_headers.update(headers)
    req = urllib.request.Request(f"{BASE_URL}{path}", data=payload, headers=all_headers)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            body = resp.read().decode()
            return resp.status, json.loads(body)
    except urllib.error.HTTPError as e:
        body = e.read().decode()
        try:
            return e.code, json.loads(body)
        except Exception:
            return e.code, body
    except Exception as ex:
        return -1, str(ex)

def check(label, status, body, expected_status, expected_keys=None):
    ok = status == expected_status
    keys_ok = True
    if expected_keys and ok:
        keys_ok = all(k in body for k in expected_keys)
    result = "PASS" if (ok and keys_ok) else "FAIL"
    log(f"[{result}] {label}")
    log(f"       status={status}  body={json.dumps(body)[:120]}")
    return result == "PASS"

log("\n--- CHECK 1: Health endpoint (no auth required) ---")
status, body = http_get("/api/v1/health")
check("GET /api/v1/health → 200", status, body, 200, ["status", "service"])

log("\n--- CHECK 2: Readiness endpoint (database connectivity) ---")
status, body = http_get("/api/v1/ready")
check("GET /api/v1/ready → 200 with database:true", status, body, 200)
db_ok = isinstance(body, dict) and body.get("database") is True
log(f"       database field: {body.get('database') if isinstance(body, dict) else 'N/A'} ({'PASS' if db_ok else 'FAIL'})")

log("\n--- CHECK 3: Authentication enforcement ---")
status, body = http_post("/api/v1/incidents", {
    "application_name": "test", "environment": "local",
    "error_type": "test", "error_message": "test", "source": "frontend"
})
check("POST /api/v1/incidents without auth → 401", status, body, 401)

log("\n--- CHECK 4: Incident creation (authenticated) ---")
incident_body = {
    "application_name": "demo-web-app",
    "environment": "local",
    "error_type": "rendering_failure",
    "error_message": "Application failed to render",
    "source": "frontend",
    "evidence": {"route": "/dashboard", "timestamp": "2026-11-14T10:00:00Z"}
}
status, body = http_post("/api/v1/incidents", incident_body, headers=HEADERS_OPERATOR)
check("POST /api/v1/incidents → 201 with incident_id",
      status, body, 201, ["incident_id", "status", "correlation_id"])
incident_id = body.get("incident_id") if isinstance(body, dict) else None
log(f"       incident_id: {incident_id}")

log("\n--- CHECK 5: Incident retrieval ---")
if incident_id:
    status, body = http_get(f"/api/v1/incidents/{incident_id}", headers=HEADERS_OPERATOR)
    check(f"GET /api/v1/incidents/{incident_id[:8]}... → 200",
          status, body, 200, ["incident_id", "status", "application_name"])
else:
    log("[SKIP] No incident_id from previous step")

log("\n--- CHECK 6: List incidents ---")
status, body = http_get("/api/v1/incidents", headers=HEADERS_OPERATOR)
check("GET /api/v1/incidents → 200 with incidents array",
      status, body, 200, ["incidents", "total"])

log("\n--- CHECK 7: Idempotency — same key, same payload ---")
idem_key = "demo-idem-key-001"
h_with_idem = {**HEADERS_OPERATOR, "Idempotency-Key": idem_key}
status1, body1 = http_post("/api/v1/incidents", incident_body, headers=h_with_idem)
status2, body2 = http_post("/api/v1/incidents", incident_body, headers=h_with_idem)
both_201 = status1 == 201 and status2 == 201
same_id = (isinstance(body1, dict) and isinstance(body2, dict) and
           body1.get("incident_id") == body2.get("incident_id"))
result = "PASS" if (both_201 and same_id) else "FAIL"
log(f"[{result}] Idempotency replay — same key/payload returns same incident_id")
log(f"       req1 status={status1}  req2 status={status2}  same_id={same_id}")

log("\n--- CHECK 8: Idempotency — same key, different payload → 409 ---")
different_body = {**incident_body, "application_name": "different-app"}
status3, body3 = http_post("/api/v1/incidents", different_body, headers=h_with_idem)
check("Same key + different payload → 409 CONFLICT", status3, body3, 409)

log("\n--- CHECK 9: Swagger UI accessible ---")
try:
    req = urllib.request.Request(f"{BASE_URL}/docs")
    with urllib.request.urlopen(req, timeout=5) as resp:
        ok = resp.status == 200 and b"swagger" in resp.read().lower()
    log(f"[{'PASS' if ok else 'FAIL'}] GET /docs → Swagger UI ({resp.status})")
except Exception as e:
    log(f"[FAIL] Swagger UI: {e}")

# ── Shutdown server ────────────────────────────────────────────────────────
log("\n--- Shutting down server ---")
server.terminate()
try:
    server.wait(timeout=5)
    log("Server terminated cleanly.")
except subprocess.TimeoutExpired:
    server.kill()
    log("Server killed after timeout.")

log("\n" + "=" * 60)
log("DEMO STARTUP VERIFICATION COMPLETE")
log("=" * 60)

LOG.write_text("\n".join(lines), encoding="utf-8")
print(f"Results written to {LOG}")
print("Last line:", lines[-2] if len(lines) >= 2 else "")
