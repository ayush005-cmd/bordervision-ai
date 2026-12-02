"""Sign the measurement scripts in (Milestone 12). Set BV_USERNAME and BV_PASSWORD (an account with the needed role, normally an ADMIN);
the token is requested with the bearer opt-in and never printed."""
import os
import sys

import httpx

API = "http://127.0.0.1:8000/api"


def client(timeout: float = 60) -> httpx.Client:
    c = httpx.Client(timeout=timeout)
    user, pw = os.environ.get("BV_USERNAME"), os.environ.get("BV_PASSWORD")
    if not user or not pw:
        sys.exit("Set BV_USERNAME and BV_PASSWORD (the API now requires a login).")
    r = c.post(f"{API}/auth/login", json={"username": user, "password": pw}, headers={"X-Auth-Mode": "bearer"})
    if r.status_code != 200:
        sys.exit(f"Login failed ({r.status_code}): {r.json().get('detail')}")
    c.headers["Authorization"] = "Bearer " + r.json()["token"]
    c.cookies.clear()
    return c
