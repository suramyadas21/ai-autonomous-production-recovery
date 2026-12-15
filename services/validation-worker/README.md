# Greenfield validation worker

The worker is deployed separately from Patch & Validation. Its process alone
can access the rootless Podman socket. The API transfers a bounded snapshot and
strict manifest over HTTPS; it never shares a host path or engine socket.

The worker listener is restricted to a loopback IP by startup configuration,
and the ASGI application rejects requests whose socket peer is not loopback.
Run the TLS reverse proxy on the same System 2 host and proxy to
`http://127.0.0.1:8080`. The API must connect to the proxy using an HTTPS URL;
HTTP URLs, embedded URL credentials, and fragments are rejected. Configure the
proxy with a trusted certificate, forward the worker Authorization header,
restrict proxy ingress to the Patch & Validation API network, and apply host
firewall/network ACLs. The bearer token is additional authentication, not a
replacement for TLS or network controls. These deployment controls have not
been verified on a real System 2 host.

The worker executes only the `greenfield-python` profile, version `1`. The
sandbox entrypoint validates both requested values and reports its actual
profile identity. The worker rejects missing or mismatched identity results as
infrastructure failures. The sandbox image is configured by immutable digest.

## System 2 deployment

1. Provision a dedicated supported Linux VM and unprivileged `validation-worker`
   account. Enable cgroup v2 CPU, memory and PID controls; provision quota-limited
   worker storage and subuid/subgid mappings. Do not put credentials in images.
2. Install a supported Podman release through the System 2 operating-system
   package process. Configure rootless Podman for that account and verify the
   engine reports `rootless: true` and the required cgroup controllers. Its
   Unix socket must be accessible only to this account.
3. Build the sandbox from a reviewed, clean Greenfield checkout. Root
   `.containerignore` excludes local secrets, environments, caches, databases,
   Git metadata and generated files from the Podman build context while leaving
   required source, tests and lock files included. `Containerfile.sandbox`
   pins the official Python base image by manifest digest, uses the Debian
   Trixie and Trixie Security snapshot dated `20261120T000000Z`, pins Git to
   package version `1:2.47.3-0+deb13u1`, and installs only exact Python versions
   from `requirements.lock`. The build rejects non-exact lock entries, installs
   with dependency resolution disabled, requires binary wheels, and runs
   `pip check`; a missing or inconsistent dependency fails the build.

   ```bash
   LOCAL_IMAGE=greenfield-validation-profile:review
   PYTHON_BASE_IMAGE=python:3.14-slim@sha256:0514bc76712d64f8bb48adcb95b1ab0d88c69fee95d62fe4c18ee948bee9b1e1
   podman pull "$PYTHON_BASE_IMAGE"
   podman build --pull=never -f services/validation-worker/Containerfile.sandbox \
     -t "$LOCAL_IMAGE" .
   ```

4. Scan the built image with the organization-approved vulnerability scanner
   and fail release on findings outside the approved policy. Generate an SBOM
   and retain both reports with the source commit and lock-file digest. For
   example, where approved tools are available:

   ```bash
   trivy image --exit-code 1 "$LOCAL_IMAGE"
   syft "$LOCAL_IMAGE" -o spdx-json=greenfield-validation-profile.spdx.json
   ```

   Tool availability and scan results are release-environment responsibilities;
   no image scan or publication has been performed by this change.
5. Publish only to the organization's approved registry. Supply the destination
   explicitly; this repository does not select a registry or publish an image.
   Capture the registry-reported digest and record it with the source commit,
   base digest, OS package version, Python lock digest, SBOM and scan report.

   ```bash
   # Set these to values approved by your release process.
   podman tag "$LOCAL_IMAGE" "$APPROVED_IMAGE_TAG"
   podman push --digestfile greenfield-validation-profile.digest "$APPROVED_IMAGE_TAG"
   cat greenfield-validation-profile.digest
   # Configure VALIDATION_WORKER_SANDBOX_IMAGE as
   # <approved-registry>/<repository>@sha256:<captured-digest>.
   ```

6. Install the worker package in a dedicated environment and configure a
   high-entropy `VALIDATION_WORKER_TOKEN`, storage root, rootless Podman socket,
   captured image digest, and a timeout from 1 through 3600 seconds. Start the
   worker with its loopback listener; the same-host TLS proxy is the only
   network-facing service.

   ```bash
   python3.14 -m venv /opt/greenfield-validation-worker/venv
   /opt/greenfield-validation-worker/venv/bin/python -m pip install \
     /srv/greenfield/services/validation-worker
   export VALIDATION_WORKER_TOKEN='<secret-from-system-2-secret-store>'
   export VALIDATION_WORKER_STORAGE_ROOT=/var/lib/greenfield-validation
   export VALIDATION_WORKER_PODMAN_SOCKET=/run/user/1000/podman/podman.sock
   export VALIDATION_WORKER_SANDBOX_IMAGE='<approved-image>@sha256:<captured-digest>'
   export VALIDATION_WORKER_JOB_TIMEOUT_SECONDS=900
   export VALIDATION_WORKER_BIND_HOST=127.0.0.1
   export VALIDATION_WORKER_PORT=8080
   /opt/greenfield-validation-worker/venv/bin/python -m validation_worker.main
   ```

   Configure the API with `VALIDATION_WORKER_URL=https://<worker-proxy-host>`
   and the same token. The API client uses normal certificate verification.
   Confirm authenticated readiness returns HTTP 200 and unauthenticated or
   non-local direct listener requests fail. Run a disposable non-production
   validation job and confirm the container and temporary workspace are removed.

System 1 development and tests use `FakeValidationEngine`; no local Podman,
container socket, privileged operation, deployment firewall check, TLS proxy
check, or real container execution has been performed here.
