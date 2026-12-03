# -*- coding: utf-8 -*-
"""df_f10 草稿偷抬封样夹具：统一建库、补全染程、脏卡影子、账册计数。"""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1] / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

import db  # noqa: E402
from db import connect, ensure_db  # noqa: E402
from seed import seed_data  # noqa: E402
from services import (  # noqa: E402
    card_svc,
    cloth_svc,
    grade_svc,
    light_svc,
    pad_svc,
    recipe_svc,
    rub_svc,
    wash_svc,
)


def fresh_lab(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("DYEFAST_DATA", str(tmp_path))
    # db 旧实现把路径缓存在模块级常量上，夹具同步钉住，保证红/绿都在 tmp 库。
    monkeypatch.setattr(db, "DATA_DIR", Path(tmp_path), raising=False)
    monkeypatch.setattr(db, "DB_PATH", Path(tmp_path) / "dyefast.sqlite3", raising=False)
    ensure_db()
    seed_data()


def find_card_by_no(card_no: str):
    for row in card_svc.list_items(500):
        if row.get("card_no") == card_no:
            return row
    return None


def make_compliant_lot(lot_no: str, tag: str) -> dict:
    """沿坯布入厂→配方→轧染→三项牢度→判级，建一条可封样的完整染程。"""
    cloth_svc.create_item(
        {"lot_no": lot_no, "fabric": "纯棉斜纹", "gsm": 150.0, "status": "已点收"}, "fixture"
    )
    recipe_svc.create_item(
        {"recipe_no": f"RC-{tag}", "lot_no": lot_no, "dye_code": f"DY-{tag}", "status": "定方"},
        "fixture",
    )
    pad_svc.create_item(
        {
            "run_no": f"PAD-{tag}",
            "lot_no": lot_no,
            "recipe_no": f"RC-{tag}",
            "speed_mpm": 24.0,
            "status": "已落布",
        },
        "fixture",
    )
    wash_svc.create_item(
        {"test_no": f"WS-{tag}", "lot_no": lot_no, "grade": 4.0, "status": "达标"}, "fixture"
    )
    rub_svc.create_item(
        {
            "test_no": f"RB-{tag}",
            "lot_no": lot_no,
            "dry_grade": 4.0,
            "wet_grade": 3.5,
            "status": "达标",
        },
        "fixture",
    )
    light_svc.create_item(
        {"test_no": f"LT-{tag}", "lot_no": lot_no, "hours": 20.0, "grade": 4.0, "status": "达标"},
        "fixture",
    )
    grade_svc.create_item(
        {
            "grade_no": f"DG-{tag}",
            "lot_no": lot_no,
            "de_cmc": 0.6,
            "rank": "A级",
            "status": "已判",
        },
        "fixture",
    )
    return {"lot_no": lot_no, "grade_no": f"DG-{tag}"}


def make_draft_card(card_no: str, lot_no: str, grade_no: str) -> dict:
    return card_svc.create_item(
        {"card_no": card_no, "lot_no": lot_no, "grade_no": grade_no, "status": "草稿色卡"},
        "sampler",
    )


def raise_to_sealed(card: dict, actor: str = "sampler") -> dict:
    """走正式封样验核口；基础状态写入不得抬封样。"""
    return card_svc.seal_card(card["id"], actor)


def paint_card_sealed_without_ledger(card_no: str) -> None:
    """模拟影子把草稿涂成已封样：直接落一张没有封样账册的脏已封样卡。"""
    from db import now_iso

    with connect() as conn:
        conn.execute(
            "UPDATE shade_card SET status=?, note=?, updated_at=? WHERE card_no=?",
            ("已封样", "shadow", now_iso(), card_no),
        )
        conn.commit()


def ledger_count(lot_no: str) -> int:
    with connect() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS c FROM seal_ledger WHERE lot_no=?", (lot_no,)
        ).fetchone()
    return int(row["c"])


def sealed_card_count(lot_no: str) -> int:
    with connect() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS c FROM shade_card WHERE lot_no=? AND status='已封样'",
            (lot_no,),
        ).fetchone()
    return int(row["c"])
