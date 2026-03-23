# Presales Agentic AI Platform

Backend-first implementation scaffold for the functional specification provided in this repository.

## Included

- FastAPI application with modular route groups
- SQLAlchemy data models for core entities
- Typed request and response schemas
- Agent orchestration loop with audit logging
- Local deterministic tool layer plus optional OpenAI-backed reasoning provider
- Approval gate framework for protected actions
- Basic automated coverage for health, workspace creation, and an end-to-end agent task

## Current API

- `GET /` web UI
- `GET /docs` Swagger UI
- `GET /api/health` health check
- `POST /api/workspaces` create workspace
- `GET /api/workspaces` list workspaces
- `POST /api/documents` register and parse a document
- `POST /api/requirements/extract` extract structured requirements
- `POST /api/solutions/generate` generate solution options
- `POST /api/compliance/build` build compliance matrix
- `POST /api/bom/generate` generate BOM draft
- `POST /api/proposal/draft` draft proposal content
- `POST /api/agent/run` run the presales orchestrator workflow
- `GET /api/agent/logs/{workspace_id}` inspect audit logs

## Run

```bash
pip install -e .[dev]
uvicorn app.main:app --reload
pytest
```

Optional `.env` configuration:

```bash
OPENAI_API_KEY=your_api_key_here
OPENAI_MODEL=gpt-5
OPENAI_REASONING_EFFORT=low
```

## Notes

- Parsing, retrieval, and BOM generation remain local and deterministic.
- When `OPENAI_API_KEY` is present in `.env`, requirement extraction, solution option generation, compliance drafting, and proposal drafting use the OpenAI Responses API, with automatic fallback to local logic on provider errors.
- The architecture is intentionally pluggable so production parsers, vector retrieval, object storage, and model providers can be swapped in behind the service interfaces.
- The current application includes a browser UI for workspace management and chat tasking at `/`.
