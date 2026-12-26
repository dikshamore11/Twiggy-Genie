# Twiggy Genie

AI food-ordering platform for India AI Open Round 2: commerce API, remote MCP server
(`/mcp`, Streamable HTTP), Genie AI agent with code-level safety, and an evaluation harness.

**Status: Phase P1** (P0 foundation + auth, profiles, addresses, API tokens, `POST /api/eval/token`).
Later phases add commerce, MCP, the agent, the eval harness, the frontend and deployment.

## API (Phase P1)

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
eval/                   evaluation harness (Phase P5)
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
