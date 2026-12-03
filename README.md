# cc-dyefast-lab · 色牢度染厂台

其他垂类 · 纺织印染色牢度与出厂色卡。

- 后端：Falcon + Waitress + SQLite  
- 前端：多 HTML 真翻页 + 织机双栏靛蓝  
- 端口：**13400**  
- 账号：`dispatcher` / `dyefast`（写）或 `observer` / `dyefast`（只读）

## 主链八页（避开坞检/冷链/矿样/窑火同骨）

坯布入厂 → 染液配方 → 轧染开车 → 皂洗牢度 → 摩擦牢度 → 日晒牢度 → 色差判级 → 出厂色卡

## 草稿色卡禁冒充已封样

- 色卡新建不得直接写「已封样」；「已封样」只能经 `POST /api/cards/{id}/seal` 验核口抬升。
- 验核口校验染程齐套（坯布已点收、配方定方、轧染已落布、三项牢度达标、色差已判且非退染），
  原子写入 `seal_ledger`（正式封样账册）并打草稿指纹。
- 对外读口（联读 `external_card`、判级 `card_cross_read`、八工序矩阵）只认账册内的正式已封样；
  无账册的脏「已封样」一律不读，留在排样条（`GET /api/cards/seal-rejects`）。
- 已封样键不得回刷；两名排样员并发抬同一色卡号只成一轨，另一席 400 并留拒因。
- `GET /api/cards/ledger-reality` 账实联剔：列出无账册的脏已封样与账册悬空行。

红档：`tests/test_df_f10_t1.py`、`tests/test_df_f10_t2.py`、`tests/test_df_f10_t3.py`；
双会话并发脚本：`scripts/race_df_draft_10.py`。

## 本地

```powershell
cd claude-workspace\scripts
python _smoke_lab_access.py --dir ..\cc-dyefast-lab --keep-up
# http://127.0.0.1:13400/login
```
