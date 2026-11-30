"""截止仍投票复现（失败测甲）：截止后正式选票仍插入，正式票面 must 零增。

截止修锚：截
方向：甲路径 —— 截止后写入整笔拒写，正式选票零增（不采用影子区）。
"""
from __future__ import annotations

import os
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("PYTHONPATH", str(ROOT / "backend"))

import db as dbmod

DB = ROOT / "data" / "test_bug_bal_dl_red.db"

from app import app  # noqa: E402


def _login(client):
    r = client.post("/api/auth/login", json={"username": "admin", "password": "admin123"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _set_deadline(proposal_id: int, ends_at: float) -> None:
    conn = dbmod.connect()
    try:
        conn.execute("UPDATE proposals SET voting_ends_at=? WHERE id=?", (ends_at, proposal_id))
        conn.commit()
    finally:
        conn.close()


def _ticket(proposal_id: int) -> dict:
    conn = dbmod.connect()
    try:
        prop = conn.execute("SELECT * FROM proposals WHERE id=?", (proposal_id,)).fetchone()
        n = conn.execute(
            "SELECT COUNT(*) c FROM ballots WHERE proposal_id=?", (proposal_id,)
        ).fetchone()["c"]
        return {
            "ballots": int(n),
            "yes": float(prop["yes_power"]),
            "no": float(prop["no_power"]),
            "abstain": float(prop["abstain_power"]),
        }
    finally:
        conn.close()


@pytest.fixture()
def client():
    prev = dbmod.DB_PATH
    dbmod.DB_PATH = DB
    if DB.exists():
        DB.unlink()
    dbmod.init_db()
    try:
        with TestClient(app) as c:
            yield c
    finally:
        dbmod.DB_PATH = prev


def test_late_ballot_rejected_zero_official(client):
    """截止修锚：截 —— 截止后正式选票仍插入的复现（期望见红）。"""
    h = _login(client)
    now = time.time()
    _set_deadline(1, now - 10.0)
    before = _ticket(1)

    code = f"BAL-SKIP-{int(now)}"
    r = client.post(
        "/api/ballots",
        headers=h,
        json={"code": code, "proposal_id": 1, "voter": "0xBBB2", "choice": "yes"},
    )

    assert r.status_code == 409, f"截止后写入必须整笔拒写：{r.status_code} {r.text}"
    after = _ticket(1)
    assert after["ballots"] == before["ballots"], "截止后不得新增正式选票"
    assert after["yes"] == pytest.approx(before["yes"]), "截止后 yes_power 不得累加"
