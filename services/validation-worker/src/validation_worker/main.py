"""Production app factory using only an explicitly configured rootless engine."""

import os
from pathlib import Path

from validation_worker.service import (
    PodmanEngine,
    WorkerService,
    create_app,
    parse_job_timeout,
    validate_listener_host,
)

_token = os.environ.get("VALIDATION_WORKER_TOKEN", "")
_storage = Path(os.environ.get("VALIDATION_WORKER_STORAGE_ROOT", "/var/lib/greenfield-validation"))
_socket = Path(os.environ.get("VALIDATION_WORKER_PODMAN_SOCKET", "/run/user/1000/podman/podman.sock"))
_image = os.environ.get("VALIDATION_WORKER_SANDBOX_IMAGE", "")
_timeout = parse_job_timeout(os.environ.get("VALIDATION_WORKER_JOB_TIMEOUT_SECONDS", "900"))
_bind_host = validate_listener_host(os.environ.get("VALIDATION_WORKER_BIND_HOST", "127.0.0.1"))
app = create_app(WorkerService(
    token=_token,
    storage_root=_storage,
    engine=PodmanEngine(socket_path=_socket, image=_image, timeout_seconds=_timeout),
))


if __name__ == "__main__":
    import uvicorn

    # The application middleware independently rejects non-loopback peers.
    uvicorn.run(app, host=_bind_host, port=int(os.environ.get("VALIDATION_WORKER_PORT", "8080")), workers=1)
