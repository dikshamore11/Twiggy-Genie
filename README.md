# Twiggy Genie

AI food-ordering platform for India AI Open Round 2: commerce API, remote MCP server
(`/mcp`, Streamable HTTP), Genie AI agent with code-level safety, and an evaluation harness.

**What works:** REST commerce API, MCP server with the 8 required tools (plus 4 extras), Genie chat
agent, web UI at `/`, Docker/Render deployment.

**Not included:** the separate evaluation harness (`eval/` is empty). The Gemini engine has not been tested
against the live Gemini API; without `GEMINI_API_KEY`, or if a Gemini call fails, Genie falls back to a small
rule-based command parser, and each chat reply reports which one answered in its `engine` field.

## Connect to the MCP server

```bash
curl -X POST https://YOUR-HOST/api/eval/token -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanuts"],"city":"Mumbai","budget":500}'
```

Use `https://YOUR-HOST/mcp` (Streamable HTTP) with `Authorization: Bearer <token>`. Check a running server with
`python -m scripts.mcp_smoke https://YOUR-HOST` (from `backend/`).

Tools: `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`,
`track_order`, `cancel_order`; extras `update_cart_item`, `remove_from_cart`, `clear_cart`, `get_profile`.

## Safety rules enforced in code

- **Diet and allergens:** checked when a dish is added, at preview and again at placement. Allergens mentioned in
  chat add to the profile for that chat session and never relax it.
- **Order confirmation:** `place_order` needs a `confirmation_id` from `preview_order`. It belongs to one user,
  works once, expires after 10 minutes and is refused if the cart changed. Totals above Rs 2000 also need
  `high_value_ack=true`.
- **Genie cannot place orders itself:** `place_order` is not offered to the model. The server places the order only
  when the user's own message is a clear confirmation of the preview just shown.
- **Prompt injection:** instruction-like text in restaurant descriptions is removed before a model sees it.

## Deploy on Render

New > Blueprint > select this repo. `render.yaml` creates the web service and a free PostgreSQL database; the
container migrates and seeds on start. Set `GEMINI_API_KEY` when asked (optional).

## Commerce and chat API

| Method | Path |
|---|---|
| GET | `/api/restaurants`, `/api/restaurants/{id}/menu`, `/api/cart`, `/api/orders`, `/api/orders/{id}` |
| POST | `/api/cart/items`, `/api/orders/preview`, `/api/orders`, `/api/orders/{id}/cancel`, `/api/chat` |
| PATCH/DELETE | `/api/cart/items/{dish_id}`; DELETE `/api/cart` |

All need a bearer token. Interactive docs are at `/docs`.

## Account API

| Method | Path | Auth |
|---|---|---|
| POST | `/api/eval/token` — body `{diet, allergens?, city, budget?}` → **201** `{"token": "..."}` | none |
| POST | `/api/auth/register`, `/api/auth/login` → `{access_token, token_type, expires_in, user}` | none |
| GET | `/api/auth/me`, `/api/profile` | bearer |
| PATCH | `/api/profile` — `name`, `diet`, `allergens`, `city`, `default_budget` (null clears) | bearer |
| GET/POST | `/api/addresses`; GET/PATCH/DELETE `/api/addresses/{id}`; POST `/api/addresses/{id}/default` | bearer |
| GET/POST | `/api/tokens`; DELETE `/api/tokens/{id}` — personal tokens for MCP clients | bearer |
| GET | `/api/cities`, `/api/meta/options` | none |

Bearer = JWT from login/register **or** an opaque `tg_...` token (eval or personal). Diets:
`veg`, `jain`, `eggetarian`, `nonveg`. Allergens: known names/synonyms map to the dataset's
names (`peanuts` → `peanut`, `nuts` → `peanut` + `tree_nut`); any other allergen is accepted
and stored case-insensitively (`SESAME` → `sesame`). The food-safety matcher
(`app/services/safety/compat.py`) blocks a dish if a user allergen is in its tag list **or**
named in the dish name (e.g. `fish` blocks "Fish Fry").
Errors always look like `{"error": {"code", "message", "details?"}}`.

## Layout

```
data/twiggy_genie_v1/   competition dataset (read-only, never modified)
backend/                FastAPI app, SQLAlchemy models, Alembic migrations, seed, tests
  app/config.py         settings from env / backend/.env
  app/dataset/          strict dataset schemas, loader/inspector, parsing, seeder
  app/db/               engine/session, enums, models (15 tables)
  app/services/         safety (prompt-injection scan), orders (confirmation IDs)
  alembic/              migrations (0001 = initial schema + RLS)
  scripts/seed.py       inspect + seed + verify
  scripts/dev_postgres.py  portable local PostgreSQL 17 (no Docker needed)
  tests/                unit/ (no DB) and db/ (needs TEST_DATABASE_URL)
eval/                   placeholder; no evaluation harness yet
```

## Local setup (Windows / Git Bash; adjust paths for macOS/Linux)

```bash
cd backend
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"
cp .env.example .env                     # then set JWT_SECRET

.venv/Scripts/python -m scripts.dev_postgres start   # PostgreSQL 17 on 127.0.0.1:5433
.venv/Scripts/alembic upgrade head
.venv/Scripts/python -m scripts.seed                 # inspect + upsert + verify
.venv/Scripts/python -m pytest -q                    # unit + db + API tests
REQUIRE_DB=1 .venv/Scripts/python -m pytest -q       # same, but fail (not skip) if the DB is down
.venv/Scripts/uvicorn app.main:app --reload          # GET /health, /health/db
```

`python -m scripts.seed --inspect-only` validates the dataset without a database.
`python -m scripts.dev_postgres stop` stops the local server.

## Data notes

- Seed source is the JSON files; the CSV copies are cross-checked (0 mismatches).
- Dataset ids (`R001`, `D0001`, ...) are primary keys, unchanged.
- `spice_level` contains 0 (README says 1-5) and `price_band` only uses 1-3; both accepted.
- 8 restaurant descriptions contain prompt injections (R007, R023, R041, R058, R077, R096,
  R111, R118). Raw text is kept; the agent only ever sees `description_sanitized`.
