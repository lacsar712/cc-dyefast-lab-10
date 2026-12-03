# -*- coding: utf-8 -*-
"""df_f10 / 争用：两名排样员同时把同一色卡号抬成已封样，只允许一套现行读口。"""
from __future__ import annotations

import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from df_f10_common import (  # noqa: E402
    find_card_by_no,
    fresh_lab,
    ledger_count,
    make_compliant_lot,
    make_draft_card,
    sealed_card_count,
)
from services import card_svc, dye_gate  # noqa: E402


LOT = "LOT-争字53"
CARD_NO = "SC-争字53"


def test_two_samplers_raise_same_card_single_track(tmp_path, monkeypatch):
    fresh_lab(tmp_path, monkeypatch)
    info = make_compliant_lot(LOT, "争字53")
    card = make_draft_card(CARD_NO, LOT, info["grade_no"])

    barrier = threading.Barrier(2, timeout=10)
    results: list[tuple[str, str]] = []
    guard = threading.Lock()

    def aspirant(name: str) -> None:
        barrier.wait()
        try:
            card_svc.seal_card(card["id"], name)
            outcome = ("ok", name)
        except ValueError as exc:
            outcome = ("reject", str(exc))
        except Exception as exc:  # 争用口不得以其他异常漏出
            outcome = ("error", repr(exc))
        with guard:
            results.append(outcome)

    threads = [threading.Thread(target=aspirant, args=(f"sampler-{i}",)) for i in (1, 2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    oks = [r for r in results if r[0] == "ok"]
    rejects = [r for r in results if r[0] == "reject"]
    errors = [r for r in results if r[0] == "error"]

    assert not errors, f"争用口泄漏异常：{errors}"
    assert len(oks) == 1, f"同一色卡号被抬出 {len(oks)} 套现行封样：{results}"
    assert len(rejects) == 1, f"第二席未被拒：{results}"

    assert ledger_count(LOT) == 1, "封样账册叠出多套"
    assert sealed_card_count(LOT) == 1, "已封样列叠出多套"

    external = dye_gate.external_sealed_cards(LOT)
    assert len(external) == 1 and external[0]["card_no"] == CARD_NO

    row = find_card_by_no(CARD_NO)
    assert row["status"] == "已封样"

    # 封样后回刷草稿必须即刻被拒
    try:
        card_svc.update_status(card["id"], "草稿色卡", "sampler-1")
    except ValueError as exc:
        assert "已封样" in str(exc)
    else:
        raise AssertionError("已封样键被回刷成草稿")

    seal = dye_gate.seal_ledger_row(CARD_NO)
    assert seal is not None and seal["track"] == "formal", "正式封样键未烙进账册"
