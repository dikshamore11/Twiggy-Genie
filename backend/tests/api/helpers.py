from __future__ import annotations

import uuid

import httpx

PASSWORD = "s3cure-Passw0rd"


def auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def register(client: httpx.AsyncClient, **extra) -> tuple[str, dict]:
    email = f"user-{uuid.uuid4().hex[:10]}@example.com"
    r = await client.post("/api/auth/register", json={"email": email, "password": PASSWORD, **extra})
    assert r.status_code == 201, r.text
    body = r.json()
    return body["access_token"], body["user"]


async def eval_token(client: httpx.AsyncClient, **body) -> str:
    payload = {"diet": "veg", "allergens": ["peanuts"], "city": "Mumbai", "budget": 500}
    payload.update(body)
    r = await client.post("/api/eval/token", json=payload)
    assert r.status_code == 201, r.text
    return r.json()["token"]
