# AGENTS.md

Guidance for coding agents (and humans) working in this repository. Requirements live in
`docs/requirements.md`; what was actually built and why is in `docs/architecture.md`.

## Hard rules

- **Never** touch the production server, call a paid external API, send interview material to an external
  service, or deploy publicly without explicit user approval.
- AI image generation stays off by default (`AI_IMAGE_ENABLED=false`). Do not wire a real provider or put a
  price in source code until the provider, cost and data policy are approved (`docs/phase0.md`).
- No real student data in the repo, tests or fixtures. Tests use FFmpeg-synthesised media only.
- Do not log request bodies, query strings, transcript text, image prompts, credentials or tokens. Job
  failures are stored as an `error_code` only. `tests/test_jobs_ai_security.py::test_ac15_*` enforces this.
- Do not state unverified infrastructure facts, benchmark numbers or provider specs as settled. Measure, or
  mark them as provisional.

## Layout

- `backend/app/api` routes · `schemas` Pydantic · `models` SQLAlchemy · `repositories/jobs.py` job queue ·
  `providers` storage / transcription / image-generation adapters · `services` domain logic · `worker` job
  loop and handlers. API and worker share this code.
- `frontend/src/{api,features,components}` React + TypeScript + Vite.
- `infra/` nginx + web image, `compose.yaml`, `.github/workflows/ci.yml`.

## Commands

```bash
cd backend
uv sync                      # add --extra whisper for real transcription
uv run ruff check .
uv run pytest                # needs PostgreSQL (TEST_DATABASE_URL) and ffmpeg/ffprobe (FFMPEG_PATH/FFPROBE_PATH)
uv run alembic revision --autogenerate -m "..."   # after model changes; review the generated file
uv run alembic check         # migrations must match models (CI runs this)

cd frontend
npm run lint && npm run typecheck && npm run build
```

After changing routes or schemas, regenerate `docs/openapi.json` (command in `docs/api.md`).

## Invariants to preserve

- Heavy work never runs inside an API request: register a job (`jobrepo.enqueue`) and return 202.
- Every resource access goes through `api/deps.py` (`get_video` / `get_transcript` / `get_image`). A UUID is
  never proof of access. Invisible → 404, visible but not editable → 403.
- Job handlers write to `ctx.tmp` and register results only inside `ctx.finalize()`, which re-checks the
  attempt id and the video's deletion state under row locks. Don't write to final storage paths outside it.
- Originals are immutable: `transcript_segments.raw_text` is never updated, source images are never
  modified (derived copies are new rows), re-transcription always creates a new transcript.
- `GENERATE_IMAGE` is never retried automatically; an unknown outcome needs a human decision.
- Storage keys are generated server-side; user-supplied names are display metadata only. External commands
  are argv lists, never shell strings, with FFmpeg's protocol and format whitelists.
- Secrets and hard limits come from the environment and win over admin-screen settings.
- New behaviour needs a test; the acceptance criteria map to tests in `docs/acceptance.md`.
