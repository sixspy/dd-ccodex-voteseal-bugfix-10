"""截止仍投票复现（争用失败测）：两路并发抢「截止写入互斥」双写。

截止修锚：截
预期：截止前一路成功、截止后一路必须被拒 —— 只许一人成功，正式票面仅增一次。
"""
from __future__ import annotations

import os
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("PYTHONPATH", str(ROOT / "backend"))

import db as dbmod

DB = ROOT / "data" / "test_bug_bal_dl_race.db"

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


def _snapshot(proposal_id: int) -> dict:
    conn = dbmod.connect()
    try:
        prop = conn.execute("SELECT * FROM proposals WHERE id=?", (proposal_id,)).fetchone()
        n = conn.execute(
            "SELECT COUNT(*) c FROM ballots WHERE proposal_id=?", (proposal_id,)
        ).fetchone()["c"]
        return {"ballots": int(n), "yes": float(prop["yes_power"])}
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


def test_race_deadline_write_single_winner(client):
    """截止修锚：截 —— 截止边界争用，只许一人成功且正式票面仅增一次。"""
    h = _login(client)
    pid = 1
    before = _snapshot(pid)
    deadline = time.time() + 2.0
    _set_deadline(pid, deadline)

    barrier = threading.Barrier(2)
    results: dict[str, int] = {}

    def _fire(tag: str, voter: str, delay: float) -> None:
        try:
            barrier.wait(timeout=5)
            if delay:
                time.sleep(delay)
            r = client.post(
                "/api/ballots",
                headers=h,
                json={"code": f"BAL-RACE-{tag}", "proposal_id": pid, "voter": voter, "choice": "yes"},
            )
            results[tag] = r.status_code
        except Exception as e:  # noqa: BLE001
            results[tag] = -1
            results[f"{tag}_err"] = str(e)

    t_early = threading.Thread(target=_fire, args=("early", "0xCCC3", 0.0))
    t_late = threading.Thread(target=_fire, args=("late", "0xDDD4", 2.6))
    t_early.start()
    t_late.start()
    t_early.join(timeout=10)
    t_late.join(timeout=10)

    after = _snapshot(pid)
    successes = [k for k, v in results.items() if v == 200]

    assert results.get("early") == 200, f"截止前一路应成功：{results}"
    assert results.get("late") == 409, f"截止后一路必须整笔拒写：{results}"
    assert len(successes) == 1, f"只许一人成功：{results}"
    assert after["ballots"] == before["ballots"] + 1, "正式票面仅增一次"
    assert after["yes"] == pytest.approx(before["yes"] + 600.0), "仅截止前一路的算力计入"
