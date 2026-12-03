# -*- coding: utf-8 -*-
"""双会话并发脚本 race_df_draft_10：两名排样员同时把同一色卡号抬成已封样。

启动一个真 Waitress 服务（临时库），走 HTTP 两个独立会话并发 POST 封样验核口，
断言只成一套现行读口，另一席被拒且拒因落排样条。
用法：python scripts/race_df_draft_10.py [--port 13410]
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.cookiejar import CookieJar
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"


class Client:
    def __init__(self, base: str) -> None:
        self.base = base
        self.jar = CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def call(self, method: str, path: str, body: dict | None = None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(
            self.base + path,
            data=data,
            method=method,
            headers={"Content-Type": "application/json"},
        )
        try:
            with self.opener.open(req, timeout=20) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8")
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError:
                payload = {"raw": raw}
            return exc.code, payload

    def login(self) -> None:
        status, body = self.call("POST", "/api/login", {"username": "dispatcher", "password": "dyefast"})
        if status != 200:
            raise SystemExit(f"登录失败：{status} {body}")


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def wait_ready(base: str, proc: subprocess.Popen, timeout: float = 30.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            raise SystemExit(f"服务提前退出，code={proc.returncode}")
        try:
            with urllib.request.urlopen(base + "/login", timeout=2) as r:
                if r.status == 200:
                    return
        except Exception:
            time.sleep(0.3)
    raise SystemExit("服务未就绪")


def build_compliant_lot(c: Client, lot: str, tag: str) -> str:
    c.call("POST", "/api/cloths", {"lot_no": lot, "fabric": "纯棉斜纹", "gsm": 150, "status": "已点收"})
    c.call("POST", "/api/recipes", {"recipe_no": f"RC-{tag}", "lot_no": lot, "dye_code": f"DY-{tag}", "status": "定方"})
    c.call("POST", "/api/pads", {"run_no": f"PAD-{tag}", "lot_no": lot, "recipe_no": f"RC-{tag}", "speed_mpm": 24, "status": "已落布"})
    c.call("POST", "/api/washes", {"test_no": f"WS-{tag}", "lot_no": lot, "grade": 4.0, "status": "达标"})
    c.call("POST", "/api/rubs", {"test_no": f"RB-{tag}", "lot_no": lot, "dry_grade": 4.0, "wet_grade": 3.5, "status": "达标"})
    c.call("POST", "/api/lights", {"test_no": f"LT-{tag}", "lot_no": lot, "hours": 20, "grade": 4.0, "status": "达标"})
    grade_no = f"DG-{tag}"
    c.call("POST", "/api/grades", {"grade_no": grade_no, "lot_no": lot, "de_cmc": 0.6, "rank": "A级", "status": "已判"})
    return grade_no


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=0)
    args = parser.parse_args()

    port = args.port or free_port()
    base = f"http://127.0.0.1:{port}"
    tmp = tempfile.mkdtemp(prefix="race_df_draft_10_")
    env = dict(os.environ)
    env.update(
        DYEFAST_DATA=tmp,
        DYEFAST_PORT=str(port),
        PYTHONPATH=str(BACKEND),
        DYEFAST_FRONTEND=str(ROOT / "frontend"),
    )
    proc = subprocess.Popen(
        [sys.executable, str(BACKEND / "main.py")],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    try:
        wait_ready(base, proc)
        host = Client(base)
        host.login()

        lot = "LOT-race-87"
        card_no = "SC-race-87"
        grade_no = build_compliant_lot(host, lot, "race87")
        status, body = host.call("POST", "/api/cards", {
            "card_no": card_no, "lot_no": lot, "grade_no": grade_no, "status": "草稿色卡",
        })
        if status != 200:
            raise SystemExit(f"建草稿卡失败：{status} {body}")
        item_id = body["item"]["id"]

        a, b = Client(base), Client(base)
        a.login(); b.login()
        barrier = threading.Barrier(2, timeout=15)
        results: list[tuple[str, int, dict]] = []
        lock = threading.Lock()

        def aspirant(client: Client, name: str) -> None:
            barrier.wait()
            st, data = client.call("POST", f"/api/cards/{item_id}/seal", {})
            with lock:
                results.append((name, st, data))

        threads = [threading.Thread(target=aspirant, args=(a, "sampler-a")),
                   threading.Thread(target=aspirant, args=(b, "sampler-b"))]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        oks = [r for r in results if r[1] == 200]
        rejects = [r for r in results if r[1] != 200]

        _, health = a.call("GET", "/api/health")
        _, report = a.call("GET", f"/api/dye/report/{lot}")
        external = report.get("external_sealed") or []
        ledger_for_lot = 1 if report.get("card_cross", {}).get("ledger") else 0
        _, reality = a.call("GET", "/api/cards/ledger-reality")
        _, cross = a.call("GET", f"/api/lot/{lot}/cross")
        external_card = cross.get("external_card")
        _, rejects_bar = a.call("GET", f"/api/cards/seal-rejects?lot_no={lot}")

        ok = (
            len(oks) == 1
            and len(rejects) == 1
            and ledger_for_lot == 1
            and reality.get("dirty_count", 0) == 0
            and len(external) == 1
            and external_card is not None
            and external_card.get("card_no") == card_no
            and len(rejects_bar.get("items", [])) >= 1
        )
        summary = {
            "ok": ok,
            "port": port,
            "card_no": card_no,
            "lot_no": lot,
            "results": [{"actor": n, "status": s, "detail": d.get("detail")} for n, s, d in results],
            "ledger_for_lot": ledger_for_lot,
            "health_counts": health.get("counts"),
            "ledger_reality": reality,
            "external_sealed_count": len(external),
            "external_card": external_card,
            "reject_rows": len(rejects_bar.get("items", [])),
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0 if ok else 1
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            proc.kill()


if __name__ == "__main__":
    raise SystemExit(main())
