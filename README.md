# Decoy Session Management System

Secure, lawful operations/training MVP for managing decoy personas, case records, disposable Android container sessions, operator notes, evidence logs, and supervisor oversight.

This project intentionally does **not** implement fraud tooling, device fingerprint spoofing, platform evasion, app-check bypasses, or unauthorized impersonation. Android containers are treated as disposable operational workspaces linked to retained case/evidence records.

## MVP Scope

- React + Vite PWA frontend for desktop and phone-sized workflows
- FastAPI backend with JWT auth, MFA-ready login, RBAC, audit logging, encrypted sensitive fields, and session timeout
- PostgreSQL, Redis, and MinIO in Docker Compose
- Android session lifecycle through Docker-backed redroid containers
- Persona binder, case creation, operator assignment, live immutable notes, basic screen view, screen recording events, evidence export with SHA-256 manifest, and audit log

## Quick Start

```bash
docker compose up --build
```

Then open:

- Frontend: http://localhost:5173
- Backend API: http://localhost:8000/docs
- MinIO console: http://localhost:9001

Seed login:

- Email: `admin@dsms.local`
- Password: `ChangeMe!234`

## Local Development

Frontend:

```bash
cd frontend
npm install
npm run dev
```

Backend:

```bash
cd backend
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

Set `DATABASE_URL` if you are not using Compose.

## Android Provider

Compose is configured with `ANDROID_PROVIDER=docker-redroid`, which uses the Docker socket mounted into the backend container to create disposable redroid containers.

Real redroid operation usually requires privileged host configuration, kernel modules, GPU/audio routing decisions, and written legal/operating procedures. Mounting `/var/run/docker.sock` gives the backend powerful host-level control, so deploy this only on an isolated Docker host dedicated to authorized operations/training.

Provider settings:

- `ANDROID_PROVIDER=docker-redroid`
- `REDROID_IMAGE=redroid/redroid:13.0.0-latest`
- `REDROID_PRIVILEGED=true`
- `REDROID_PULL_IMAGE=false` to avoid surprise large pulls at runtime; set to `true` if you want the backend to pull the configured image when sessions start
- `REDROID_PUBLISH_ADB=true` for local testing; Docker assigns a random host port for container port `5555`
- `REDROID_BOOT_ARGS` defaults to `androidboot.use_memfd=true` plus guest GPU/display settings so hosts without `/dev/ashmem` can boot Android
- `REDROID_BOOT_WAIT_SECONDS=120` makes the API wait for `sys.boot_completed=1` before marking the session running
- `SCRCPY_WEBRTC_GATEWAY_URL` optionally points the PWA basic screen view at a scrcpy/WebRTC gateway

The provider boundary is deliberately narrow:

- create/start
- stop
- destroy temporary data
- capture screenshot metadata
- recording start/stop metadata

No device fingerprint spoofing, app-check bypassing, or platform evasion is included.

## Evidence Export

`GET /api/evidence/export/{case_id}` produces a ZIP containing case/persona/session/note/audit/evidence JSON plus `SHA256SUMS.json` for chain-of-custody verification.
