# Workspace

## Overview

pnpm workspace monorepo using TypeScript. Each package manages its own dependencies.

## Stack

- **Monorepo tool**: pnpm workspaces
- **Node.js version**: 24
- **Package manager**: pnpm
- **TypeScript version**: 5.9
- **API framework**: Express 5
- **Database**: PostgreSQL + Drizzle ORM
- **Validation**: Zod (`zod/v4`), `drizzle-zod`
- **API codegen**: Orval (from OpenAPI spec)
- **Build**: esbuild (CJS bundle)

## Key Commands

- `pnpm run typecheck` — full typecheck across all packages
- `pnpm run build` — typecheck + build all packages
- `pnpm --filter @workspace/api-spec run codegen` — regenerate API hooks and Zod schemas from OpenAPI spec
- `pnpm --filter @workspace/db run push` — push DB schema changes (dev only)
- `pnpm --filter @workspace/api-server run dev` — run API server locally

See the `pnpm-workspace` skill for workspace structure, TypeScript setup, and package details.

## Streamlit App: AI Video Agent

Lives in `streamlit-app/` (not part of the pnpm workspace).

- **Entry**: `streamlit-app/app.py`
- **Config**: `streamlit-app/.streamlit/config.toml` (binds to `0.0.0.0:5000`)
- **Workflow**: `AI Video Agent` runs `streamlit run app.py --server.port 5000`
- **Secrets used**: `GEMINI_API_KEY`, `HERA_API_KEY`
- **Python deps**: `streamlit`, `google-generativeai`, `requests`
- **Flow**: paste source text → Gemini (`gemini-2.5-flash`) streams its reasoning and extracts a viral hook + video prompt → on confirmation, POSTs to `https://api.hera.video/v1/videos` and polls `GET /v1/videos/{id}` until the rendered MP4 is ready.
