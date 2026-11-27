# AI Autonomous Production Recovery Platform

Local-first demonstration platform for AI-assisted incident investigation, patch generation, independent validation and controlled recovery.

## Documentation

- `docs/business-requirements.md` — approved business requirements
- `docs/architecture-design.md` — approved architecture and design
- `.kiro/specs/ai-production-recovery/` — Kiro specification (requirements, design, tasks)

## Services

| Service | Directory | Port |
|---|---|---|
| Frontend Dashboard | `frontend/` | 5173 |
| Core API | `services/core-api/` | 8000 |
| Recovery Orchestrator | `services/recovery-orchestrator/` | 8001 |
| AI Investigation Service | `services/ai-investigation/` | 8002 |
| Patch and Validation Service | `services/patch-validation/` | 8003 |

## Quick Start

```bash
cp .env.example .env
# Edit .env with real values
docker compose up --build
```

See `docs/architecture-design.md` for full setup instructions.

## Status

Implementation in progress. See `.kiro/specs/ai-production-recovery/tasks.md` for task status.
