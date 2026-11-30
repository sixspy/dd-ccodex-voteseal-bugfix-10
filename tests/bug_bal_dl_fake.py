"""截止仍投票复现（失败测乙）：法定人数页把迟到票当成有效出席（假绿）。

截止修锚：截
假绿须拆到异服务：本用例只经法定人数服务读取，验证其剔除迟到票。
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

DB = ROOT / "data" / "test_bug_bal_dl_fake.db"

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


def _inject_late_ballot(proposal_id: int, voter: str, choice: str, power: float, at: float) -> None:
    """模拟缺陷已发生的坏账：迟到票落库，且被错计入正式票面聚合。"""
    conn = dbmod.connect()
    try:
        conn.execute(
            "INSERT INTO ballots(code,proposal_id,voter,choice,power,created_at,note) "
            "VALUES(?,?,?,?,?,?,?)",
            (f"BAL-LATE-{int(at)}", proposal_id, voter, choice, power, at, "late"),
        )
        col = {"yes": "yes_power", "no": "no_power", "abstain": "abstain_power"}[choice]
        conn.execute(f"UPDATE proposals SET {col}={col}+? WHERE id=?", (power, proposal_id))
        conn.commit()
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


def test_quorum_preview_excludes_late_ballot(client):
    """截止修锚：截 —— 迟到票不得被算作有效出席（期望见红）。"""
    h = _login(client)
    now = time.time()
    _set_deadline(1, now - 10.0)
    _inject_late_ballot(1, "0xEEE5", "yes", 200.0, now)

    r = client.get("/api/quorum/preview/1", headers=h)
    assert r.status_code == 200, r.text
    body = r.json()

    # 正式出席 = 聚合 1400 - 迟到 200 = 1200；总票权 3200；法定 4000bps 未达。
    assert body["cast_power"] == pytest.approx(1200.0), body
    assert body["turnout_bps"] == 3750, body
    assert body["quorum_reached"] is False, body
    assert body["would_pass"] is False, body


def test_tally_excludes_late_ballot_from_passline(client):
    """截止修锚：截 —— 迟到票不得改通过线（最终计票亦剔除迟到票）。"""
    h = _login(client)
    now = time.time()
    _set_deadline(1, now - 10.0)
    _inject_late_ballot(1, "0xEEE5", "yes", 200.0, now)

    # 截止后可计票；迟到 200 yes 若被计入会把 1200/3200=37.5% 抬到 1400/3200=43.75%，
    # 但两者均未达 4000bps，故状态都应为 failed —— 关键断言是聚合未被迟到票改写通过线。
    conn = dbmod.connect()
    yes_agg = float(conn.execute("SELECT yes_power FROM proposals WHERE id=1").fetchone()[0])
    conn.close()
    assert yes_agg == pytest.approx(1400.0), "聚合含迟到票（缺陷已发生）"

    r = client.post("/api/proposals/1/tally", headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "failed", body
