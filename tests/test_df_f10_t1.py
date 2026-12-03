# -*- coding: utf-8 -*-
"""df_f10 / 甲：排样席把草稿色卡直接抬成已封样必须被拒，正式列零增、卡保持草稿。"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402

from df_f10_common import (  # noqa: E402
    find_card_by_no,
    fresh_lab,
    ledger_count,
    make_compliant_lot,
    make_draft_card,
    sealed_card_count,
)
from services import card_svc, cloth_svc, dye_gate  # noqa: E402


LOT = "LOT-甲字31"
CARD_NO = "SC-甲字31"


def _fixture(tmp_path, monkeypatch):
    fresh_lab(tmp_path, monkeypatch)
    info = make_compliant_lot(LOT, "甲字31")
    card = make_draft_card(CARD_NO, LOT, info["grade_no"])
    return info, card


def test_draft_cannot_be_promoted_by_status_write(tmp_path, monkeypatch):
    info, card = _fixture(tmp_path, monkeypatch)
    before = sealed_card_count(LOT)

    with pytest.raises(ValueError) as exc:
        card_svc.update_status(card["id"], "已封样", "sampler-a")
    msg = str(exc.value)
    assert "草稿色卡" in msg and "封样" in msg

    row = find_card_by_no(CARD_NO)
    assert row is not None
    assert row["status"] == "草稿色卡", "草稿色卡被写出已封样"
    assert sealed_card_count(LOT) == before, "现行已封样列上涨"
    assert ledger_count(LOT) == 0, "正式封样账册零增被破坏"


def test_draft_create_cannot_claim_sealed(tmp_path, monkeypatch):
    _fixture(tmp_path, monkeypatch)
    before = sealed_card_count(LOT)

    with pytest.raises(ValueError):
        card_svc.create_item(
            {
                "card_no": CARD_NO + "-影子",
                "lot_no": LOT,
                "grade_no": "DG-甲字31",
                "status": "已封样",
            },
            "sampler-b",
        )
    assert sealed_card_count(LOT) == before


def test_cloth_snapshot_keeps_draft_and_no_external_leak(tmp_path, monkeypatch):
    info, card = _fixture(tmp_path, monkeypatch)
    with pytest.raises(ValueError):
        card_svc.update_status(card["id"], "已封样", "sampler-a")

    snap = cloth_svc.lot_snapshot(LOT)
    assert snap["card"]["status"] == "草稿色卡", "坯布联读把草稿涂成已封样"
    assert cloth_svc.seal_side_lock(LOT)["locked"] is False, "草稿本身不应污染对外读"
    assert dye_gate.external_sealed_cards(LOT) == []
