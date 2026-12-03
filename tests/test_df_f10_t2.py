# -*- coding: utf-8 -*-
"""df_f10 / 乙：对外齐套灯不得把草稿/影子涂成已封样；判级联读与色卡表对读。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from df_f10_common import (  # noqa: E402
    fresh_lab,
    ledger_count,
    make_compliant_lot,
    make_draft_card,
    paint_card_sealed_without_ledger,
    raise_to_sealed,
)
from services import cloth_svc, dye_gate, grade_svc  # noqa: E402


LOT = "LOT-乙字42"
CARD_NO = "SC-乙字42"


def test_external_read_rejects_shadow_sealed(tmp_path, monkeypatch):
    fresh_lab(tmp_path, monkeypatch)
    info = make_compliant_lot(LOT, "乙字42")
    make_draft_card(CARD_NO, LOT, info["grade_no"])
    # 影子绕过写口，直接把草稿行涂成已封样
    paint_card_sealed_without_ledger(CARD_NO)

    assert ledger_count(LOT) == 0

    cross = grade_svc.card_cross_read(LOT)
    assert cross["card_status"] == "已封样"  # 排样屏详情仍能看到脏卡态
    assert cross["sealed"] is False, "判级联读把无账册的已封样当成正式封样"
    assert cross["formal_card_no"] is None

    stage = next(r for r in dye_gate.stage_matrix(LOT) if r["stage"] == "出厂色卡")
    assert stage["ok"] is False, "对外齐套灯误把草稿涂成已封样"

    assert dye_gate.external_sealed_cards(LOT) == [], "对外栏读进脏已封样"

    lock = cloth_svc.seal_side_lock(LOT)
    assert lock["locked"] is True


def test_external_read_still_sees_formal_seal(tmp_path, monkeypatch):
    fresh_lab(tmp_path, monkeypatch)
    info = make_compliant_lot(LOT, "乙字42")
    card = make_draft_card(CARD_NO, LOT, info["grade_no"])
    sealed = raise_to_sealed(card)
    assert sealed["status"] == "已封样"

    cross = grade_svc.card_cross_read(LOT)
    assert cross["sealed"] is True
    assert cross["formal_card_no"] == CARD_NO

    stage = next(r for r in dye_gate.stage_matrix(LOT) if r["stage"] == "出厂色卡")
    assert stage["ok"] is True

    external = dye_gate.external_sealed_cards(LOT)
    assert len(external) == 1 and external[0]["card_no"] == CARD_NO


def test_ledger_reality_lists_dirty_sealed(tmp_path, monkeypatch):
    fresh_lab(tmp_path, monkeypatch)
    info = make_compliant_lot(LOT, "乙字42")
    make_draft_card(CARD_NO, LOT, info["grade_no"])
    paint_card_sealed_without_ledger(CARD_NO)

    reality = dye_gate.ledger_reality()
    assert any(x["card_no"] == CARD_NO for x in reality["sealed_without_ledger"])
