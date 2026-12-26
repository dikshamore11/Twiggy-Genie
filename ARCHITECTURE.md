# Architecture

One FastAPI service serves the web UI, REST API, Genie chat and remote MCP server. PostgreSQL holds all state.

```
Browser UI (/) ----> REST /api/* ----+
                     /api/chat ------+--> commerce services --> PostgreSQL
MCP client --------> /mcp -----------+    (diet, allergen and confirmation checks)
                     /api/chat ------> Gemini API (optional)
```

## Components

| Part | Location |
|---|---|
| App entry point | `backend/app/main.py` |
| REST routes | `backend/app/api/routers/` |
| Commerce rules: search, cart, orders | `backend/app/services/commerce/` |
| Diet and allergen checks, injection scan | `backend/app/services/safety/` |
| MCP server (Streamable HTTP, stateless) | `backend/app/mcp_server/server.py` |
| Genie agent | `backend/app/services/agent/genie.py` |
| Web UI (single static page, no build step) | `backend/app/static/index.html` |
| Models and migrations | `backend/app/db/`, `backend/alembic/` |
| Dataset and seeding | `data/twiggy_genie_v1/`, `backend/app/dataset/` |

## Main decisions

- **One rule layer.** REST, MCP and Genie call the same services, so no entry point can skip a safety check.
- **Identity comes from the bearer token.** No tool or route accepts a user id.
- **Orders take two steps.** `preview_order` stores a confirmation tied to the user, cart contents and address.
  `place_order` locks and checks it, re-checks safety, then marks it used in the same transaction as the order.
- **The model cannot place orders.** `place_order` is not among its tools. The server places an order only when the
  user's own message clearly confirms the preview just shown. Totals above Rs 2000 need a second typed phrase.
- **Chat can only tighten limits.** Allergens and spending limits mentioned in chat add to the stored profile.
  Allergens are enforced; a spending limit produces a warning.
- **Restaurant text is untrusted.** Instruction-like sentences are removed at seed time.
- **Fallback engine.** Without a Gemini key, or if a call fails, a rule-based parser answers using the same tools.

## Order simulation

There is no real kitchen, courier or payment. Order status advances with time, based on preparation and travel
estimates.

## Deployment

`Dockerfile` runs migrations, seeds the catalogue (safe to repeat) and starts the server. `render.yaml` defines the
web service and database. Secrets come only from environment variables.

## Known gaps

- There is no scored evaluation harness. `backend/tests/` holds the automated tests, and
  `backend/scripts/mcp_smoke.py` checks a running MCP server.
- The Gemini engine has not been tested against the live API.
- Rate limits are kept in memory, so they apply per server instance.
