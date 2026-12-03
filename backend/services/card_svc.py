# -*- coding: utf-8 -*-
"""色牢度染厂台 · 出厂色卡（纺织印染主链，非冷链/坞检/矿样同骨）。"""
from __future__ import annotations

import hashlib
import sqlite3
from typing import Any

from db import audit, connect, now_iso

DRAFT = "草稿色卡"
SEALED = "已封样"
VOID = "作废"


def _fingerprint(item: dict[str, Any]) -> str:
    raw = "|".join(str(item.get(k) or "") for k in ("card_no", "lot_no", "grade_no", "created_at"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def ledger_row(card_no: str) -> dict[str, Any] | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM seal_ledger WHERE card_no=?", (card_no,)).fetchone()
    return dict(row) if row else None


def sealed_cards(lot_no: str | None = None, limit: int = 500) -> list[dict[str, Any]]:
    """对外现行读口：只认写进正式封样账册、且色卡态仍为已封样的卡。"""
    sql = (
        "SELECT c.* FROM shade_card c JOIN seal_ledger l ON l.card_no = c.card_no "
        "WHERE c.status=? AND l.track='formal'"
    )
    args: list[Any] = [SEALED]
    if lot_no:
        sql += " AND c.lot_no=?"
        args.append(lot_no)
    sql += " ORDER BY c.id DESC LIMIT ?"
    args.append(limit)
    with connect() as conn:
        rows = conn.execute(sql, tuple(args)).fetchall()
    return [dict(r) for r in rows]


def official_card(lot_no: str) -> dict[str, Any] | None:
    rows = sealed_cards(lot_no, 1)
    return rows[0] if rows else None


def _reject(conn: sqlite3.Connection, card_no: str, lot_no: str, reason: str, actor: str) -> None:
    conn.execute(
        "INSERT INTO seal_reject(card_no, lot_no, reason, actor, created_at) VALUES (?,?,?,?,?)",
        (card_no, lot_no, reason, actor, now_iso()),
    )


def list_items(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM shade_card ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM shade_card WHERE id=?", (item_id,)).fetchone()
    return dict(r) if r else None


def create_item(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = dict(payload or {})
    data.setdefault("status", '草稿色卡')
    data.setdefault("note", '')
    data.setdefault("actor", 'system')
    if data.get("card_no") in (None, ""):
        raise ValueError("card_no不能为空")
    if data.get("lot_no") in (None, ""):
        raise ValueError("lot_no不能为空")
    if data.get("grade_no") in (None, ""):
        raise ValueError("grade_no不能为空")
    if data.get("status") in (None, ""):
        raise ValueError("status不能为空")
    if data.get("status") == SEALED:
        raise ValueError(
            "色卡新建不得直接写「已封样」；对外封样须走封样验核口 card_svc.seal_card"
        )


    data["created_at"] = now_iso()
    data["updated_at"] = now_iso()
    if 'actor' in ['card_no', 'lot_no', 'grade_no', 'status', 'note', 'actor', 'created_at', 'updated_at']:
        data["actor"] = actor or data.get("actor") or "system"
    cols = ['card_no', 'lot_no', 'grade_no', 'status', 'note', 'actor', 'created_at', 'updated_at']
    values = [data.get(c) for c in cols]
    ph = ", ".join("?" for _ in cols)
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO shade_card (" + ", ".join(cols) + ") VALUES (" + ph + ")",
            values,
        )
        conn.commit()
        item_id = int(cur.lastrowid)
    audit("shade_card", item_id, "create", "出厂色卡写入", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    return item


def update_status(item_id: int, status: str, actor: str) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    from services.policy import transition_note, validate_status
    validate_status("shade_card", status)
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    card_no = str(old.get("card_no") or "")
    if status == SEALED:
        with connect() as conn:
            _reject(conn, card_no, str(old.get("lot_no") or ""), "草稿色卡不得冒充已封样（状态写入口）", actor)
            conn.commit()
        raise ValueError(
            "草稿色卡不得冒充已封样：封样须走封样验核口（card_svc.seal_card），状态写入口不受理"
        )
    if str(old.get("status")) == SEALED and status == DRAFT:
        raise ValueError("已封样键不得回刷成草稿；账册已烙，回刷一律拒")
    with connect() as conn:
        conn.execute(
            "UPDATE shade_card SET status=?, updated_at=? WHERE id=?",
            (status, now_iso(), item_id),
        )
        conn.commit()
    audit("shade_card", item_id, "status", transition_note("shade_card", str(old.get("status")), status), actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    return item


def recent_rejects(lot_no: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
    """排样条拒因：草稿偷抬封样被拒的最近记录。"""
    sql = "SELECT * FROM seal_reject"
    args: list[Any] = []
    if lot_no:
        sql += " WHERE lot_no=?"
        args.append(lot_no)
    sql += " ORDER BY id DESC LIMIT ?"
    args.append(limit)
    with connect() as conn:
        rows = conn.execute(sql, tuple(args)).fetchall()
    return [dict(r) for r in rows]


def seal_card(item_id: int, actor: str) -> dict[str, Any]:
    """正式封样验核口：草稿→已封样，并原子写入封样账册。同一色卡号只容一轨。"""
    from services.dye_gate import can_seal_card
    from services.policy import transition_note

    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    card_no = str(old.get("card_no") or "")
    lot_no = str(old.get("lot_no") or "")
    if str(old.get("status")) != DRAFT:
        raise ValueError(f"只有草稿色卡可抬封样，当前为「{old.get('status')}」")

    gate = can_seal_card(lot_no)
    if not gate.get("ok"):
        reason = "染程未齐套：" + "；".join(gate.get("blockers") or [])
        with connect() as conn:
            _reject(conn, card_no, lot_no, reason, actor)
        raise ValueError(reason)

    now = now_iso()
    fingerprint = _fingerprint(old)
    try:
        with connect() as conn:
            # BEGIN IMMEDIATE 串行化争用：另一席已抬走时会等锁，读到非草稿即拒。
            conn.execute("BEGIN IMMEDIATE")
            cur = conn.execute(
                "SELECT status FROM shade_card WHERE id=?", (item_id,)
            ).fetchone()
            if not cur or str(cur["status"]) != DRAFT:
                _reject(
                    conn,
                    card_no,
                    lot_no,
                    "色卡已被抬走或非草稿，拒绝并立第二套现行读口",
                    actor,
                )
                conn.execute("COMMIT")
                raise ValueError("色卡已被抬走或非草稿，拒绝并立第二套现行读口")
            if conn.execute(
                "SELECT 1 FROM seal_ledger WHERE card_no=?", (card_no,)
            ).fetchone():
                _reject(conn, card_no, lot_no, "该色卡号已存在封样账册，禁止并立第二套", actor)
                conn.execute("COMMIT")
                raise ValueError("该色卡号已存在封样账册，禁止并立第二套")
            conn.execute(
                "UPDATE shade_card SET status=?, note=?, updated_at=? WHERE id=?",
                (SEALED, f"封样指纹 {fingerprint}", now, item_id),
            )
            conn.execute(
                "INSERT INTO seal_ledger(card_no, lot_no, grade_no, track, draft_fingerprint,"
                " sealed_at, actor, note) VALUES (?,?,?,?,?,?,?,?)",
                (card_no, lot_no, str(old.get("grade_no") or ""), "formal", fingerprint, now, actor, "正式封样"),
            )
            conn.execute("COMMIT")
    except sqlite3.OperationalError as exc:
        if "locked" in str(exc).lower() or "busy" in str(exc).lower():
            with connect() as conn:
                _reject(conn, card_no, lot_no, "封样写口争用超时，拒绝并立两套", actor)
            raise ValueError("封样写口争用超时，拒绝并立两套") from exc
        raise
    except sqlite3.IntegrityError as exc:
        with connect() as conn:
            _reject(conn, card_no, lot_no, "封样账册唯一约束冲突", actor)
        raise ValueError("该色卡号已有现行封样，禁止并立两套") from exc

    audit("shade_card", item_id, "seal", transition_note("shade_card", DRAFT, SEALED), actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    return item


def search_keyword(kw: str) -> list[dict[str, Any]]:
    kw = (kw or "").strip()
    rows = list_items(500)
    if not kw:
        return rows
    return [r for r in rows if kw in "|".join(str(v) for v in r.values())]


def summarize() -> dict[str, Any]:
    rows = list_items(500)
    by: dict[str, int] = {}
    for r in rows:
        st = str(r.get("status") or "未知")
        by[st] = by.get(st, 0) + 1
    return {"title": "出厂色卡", "total": len(rows), "by_status": by}


def page_bundle() -> dict[str, Any]:
    return {
        "service": "card_svc.py",
        "title": "出厂色卡",
        "table": "shade_card",
        "summary": summarize(),
        "sealed_resources": ["seal_ledger"],
        "note": "出厂色卡写口只服务本工序；草稿色卡不得冒充已封样，对外只认正式封样账册。",
    }


def lot_snapshot(lot_no: str) -> dict[str, Any]:
    with connect() as conn:
        cloth = conn.execute("SELECT * FROM cloth_lot WHERE lot_no=? ORDER BY id DESC LIMIT 1", (lot_no,)).fetchone()
        recipe = conn.execute("SELECT * FROM dye_recipe WHERE lot_no=? ORDER BY id DESC LIMIT 1", (lot_no,)).fetchone()
        pad = conn.execute("SELECT * FROM pad_run WHERE lot_no=? ORDER BY id DESC LIMIT 1", (lot_no,)).fetchone()
        wash = conn.execute("SELECT * FROM wash_fast WHERE lot_no=? ORDER BY id DESC LIMIT 1", (lot_no,)).fetchone()
        rub = conn.execute("SELECT * FROM rub_fast WHERE lot_no=? ORDER BY id DESC LIMIT 1", (lot_no,)).fetchone()
        light = conn.execute("SELECT * FROM light_fast WHERE lot_no=? ORDER BY id DESC LIMIT 1", (lot_no,)).fetchone()
        grade = conn.execute("SELECT * FROM delta_grade WHERE lot_no=? ORDER BY id DESC LIMIT 1", (lot_no,)).fetchone()
        card = conn.execute("SELECT * FROM shade_card WHERE lot_no=? ORDER BY id DESC LIMIT 1", (lot_no,)).fetchone()
    return {
        "lot_no": lot_no,
        "cloth": dict(cloth) if cloth else None,
        "recipe": dict(recipe) if recipe else None,
        "pad": dict(pad) if pad else None,
        "wash": dict(wash) if wash else None,
        "rub": dict(rub) if rub else None,
        "light": dict(light) if light else None,
        "grade": dict(grade) if grade else None,
        "card": dict(card) if card else None,
    }


def loom_check_01() -> str:
    """织机值班核对 1：出厂色卡与邻工序对照。"""
    s = summarize()
    return '出厂色卡核对1 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_02() -> str:
    """织机值班核对 2：出厂色卡与邻工序对照。"""
    s = summarize()
    return '出厂色卡核对2 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_03() -> str:
    """织机值班核对 3：出厂色卡与邻工序对照。"""
    s = summarize()
    return '出厂色卡核对3 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_04() -> str:
    """织机值班核对 4：出厂色卡与邻工序对照。"""
    s = summarize()
    return '出厂色卡核对4 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_05() -> str:
    """织机值班核对 5：出厂色卡与邻工序对照。"""
    s = summarize()
    return '出厂色卡核对5 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_06() -> str:
    """织机值班核对 6：出厂色卡与邻工序对照。"""
    s = summarize()
    return '出厂色卡核对6 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_07() -> str:
    """织机值班核对 7：出厂色卡与邻工序对照。"""
    s = summarize()
    return '出厂色卡核对7 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_08() -> str:
    """织机值班核对 8：出厂色卡与邻工序对照。"""
    s = summarize()
    return '出厂色卡核对8 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_09() -> str:
    """织机值班核对 9：出厂色卡与邻工序对照。"""
    s = summarize()
    return '出厂色卡核对9 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_10() -> str:
    """织机值班核对 10：出厂色卡与邻工序对照。"""
    s = summarize()
    return '出厂色卡核对10 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_11() -> str:
    """织机值班核对 11：出厂色卡与邻工序对照。"""
    s = summarize()
    return '出厂色卡核对11 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_12() -> str:
    """织机值班核对 12：出厂色卡与邻工序对照。"""
    s = summarize()
    return '出厂色卡核对12 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_13() -> str:
    """织机值班核对 13：出厂色卡与邻工序对照。"""
    s = summarize()
    return '出厂色卡核对13 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_14() -> str:
    """织机值班核对 14：出厂色卡与邻工序对照。"""
    s = summarize()
    return '出厂色卡核对14 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_15() -> str:
    """织机值班核对 15：出厂色卡与邻工序对照。"""
    s = summarize()
    return '出厂色卡核对15 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def loom_check_16() -> str:
    """织机值班核对 16：出厂色卡与邻工序对照。"""
    s = summarize()
    return '出厂色卡核对16 total=' + str(s['total']) + ' by=' + str(s['by_status'])


def loom_bundle() -> list[str]:
    return [fn() for fn in [loom_check_01, loom_check_02, loom_check_03, loom_check_04, loom_check_05, loom_check_06, loom_check_07, loom_check_08, loom_check_09, loom_check_10, loom_check_11, loom_check_12, loom_check_13, loom_check_14, loom_check_15, loom_check_16]]
