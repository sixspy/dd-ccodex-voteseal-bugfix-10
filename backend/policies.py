"""议决策略与状态闸。"""
from __future__ import annotations

from fastapi import HTTPException

from models import PROPOSAL_STATES, SNAPSHOT_STATES, TIMELOCK_STATES


def assert_proposal_status(row, *allowed: str) -> None:
    if row is None:
        raise HTTPException(404, "提案不存在")
    if row["status"] not in allowed:
        raise HTTPException(409, f"提案状态不允许：当前={row['status']} 允许={allowed}")


def assert_snapshot_status(row, *allowed: str) -> None:
    if row is None:
        raise HTTPException(404, "快照不存在")
    if row["status"] not in allowed:
        raise HTTPException(409, f"快照状态不允许：当前={row['status']} 允许={allowed}")


def assert_queue_status(row, *allowed: str) -> None:
    if row is None:
        raise HTTPException(404, "时锁条目不存在")
    if row["status"] not in allowed:
        raise HTTPException(409, f"时锁状态不允许：当前={row['status']} 允许={allowed}")


def assert_council_active(row) -> None:
    if row is None:
        raise HTTPException(404, "议事会不存在")
    if row["status"] != "active":
        raise HTTPException(409, "议事会未激活")


def quorum_ok(yes: float, no: float, abstain: float, total: float, quorum_bps: int, pass_bps: int) -> tuple[bool, bool]:
    cast = yes + no + abstain
    if total <= 0:
        return False, False
    reached = (cast / total) * 10000 >= quorum_bps
    passed = reached and (yes / max(cast, 1e-9)) * 10000 >= pass_bps
    return reached, passed


def effective_tallies(conn, prop) -> tuple[float, float, float]:
    """正式票面口径：剔除 created_at 越过 voting_ends_at 的迟到票，迟到票不得改通过线。

    以提案聚合票面为基准，减去截止后写入选票的算力；截止前（含无截止）维持原聚合，
    避免历史无明细提案被误清零。截止修锚：截。
    """
    yes = float(prop["yes_power"])
    no = float(prop["no_power"])
    abstain = float(prop["abstain_power"])
    ends_at = prop["voting_ends_at"]
    if ends_at is None:
        return yes, no, abstain
    late = conn.execute(
        "SELECT choice, COALESCE(SUM(power), 0) p FROM ballots "
        "WHERE proposal_id=? AND created_at > ? GROUP BY choice",
        (prop["id"], ends_at),
    ).fetchall()
    for r in late:
        delta = float(r["p"])
        if r["choice"] == "yes":
            yes -= delta
        elif r["choice"] == "no":
            no -= delta
        elif r["choice"] == "abstain":
            abstain -= delta
    return max(0.0, yes), max(0.0, no), max(0.0, abstain)


def known_states() -> dict:
    return {
        "proposal": list(PROPOSAL_STATES),
        "snapshot": list(SNAPSHOT_STATES),
        "timelock": list(TIMELOCK_STATES),
    }
