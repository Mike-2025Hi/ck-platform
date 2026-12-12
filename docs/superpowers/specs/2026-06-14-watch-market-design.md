# 看盘与策略监控设计（watch-market）

> **Status:** Approved for planning (2026-06-14)  
> **Replaces:** S11 全 A 监控池扫描思路；保留 K 线、账户交易、看分曲线  
> **Architecture:** §3.1 五层模型 + §16 网络层与数据服务

## 1. 背景与目标

### 1.1 问题

S11 `/trade` 将「看盘」实现为全 A 监控池 + `quotes.json` 驱动列表，导致：

- 与外部交易网站功能重复（全 A 实时行情）
- `quotes.json` 局部 refresh 会缩小列表（已部分修复为 warehouse 股票池，但仍依赖全量行情）
- 评分仅覆盖 sim 账户配置的少量 `symbols`，与「全 A 策略榜」预期不符
- 业务逻辑（排序 Top 800、tracked universe）易落在 L5 ck-web，违反分层

### 1.2 目标

| 做 | 不做 |
|----|------|
| 按账户策略全 A 批算，展示 **Top 800** | 全 A 实时行情大表 |
| **自选监控池**（config + CLI 个人池）：现价、K 线、策略分 | research 评分进 `/trade` |
| 布局：**上自选 / 下 Top 800**（可折叠） | 板块/概念筛选（预留字段） |
| 全 A 算分默认 **30 分钟**，可配置 | 秒级全 A 重算 |
| `versions.json` 版本总线 + WS digest 按需刷新 UI | sim/market → web 跨进程回调 |

### 1.3 非目标（第一期）

- 板块/概念数据与筛选 UI
- Web 端编辑自选（`PUT` API）
- `snapshot.parquet` 全市场扫描产物
- research lane 评分与 sim 评分对比

---

## 2. 分层职责

```
┌─ OS 调度 (launchd / cron) ─────────────────────────────────────┐
│  ck-data ingest          → warehouse/daily                       │
│  ck-market feed          → quotes.json, versions.quotes          │
│  ck-market watchlist     → watchlists/user.json, versions.watch  │
│  ck-sim score-batch      → scores/{id}/rankings.json, versions   │
│  ck-sim run              → sim/{id}/account.json, versions.sim  │
└──────────────────────────────────────────────────────────────────┘
                              │
                              ▼
                    runtime/versions.json  (merge 写, contracts schema)
                              │
                              ▼
┌─ L5 ck-web (只读) ──────────────────────────────────────────────┐
│  GET /api/versions, /api/.../rankings, /api/market/watchlists    │
│  WS /ws → 每 3s 读 versions.json 推 digest                       │
│  浏览器 digest 变化 → 按需 HTTP 拉对应区块                          │
└──────────────────────────────────────────────────────────────────┘
```

**依赖方向（不变）：** `ck-web` ❌ import `ck-market` / `ck-sim` / `ck-data` 实现；仅 `ck-contracts` + 读 runtime/warehouse 文件。

---

## 3. 配置

### 3.1 算分调度 — `config/sim/scoring.yaml`

```yaml
interval_min: 30              # 可配置 5 / 15 / 30 / 60
universe: warehouse_full_a    # 打分 universe；与账户 symbols 分离
top_n_display: 800
patch_intraday_from_quotes: true   # §16.9.3
```

### 3.2 行情 feed — `config/market/feed.yaml`

```yaml
interval_sec: 60
respect_session: true
universe:
  mode: tracked    # 非 warehouse 全 A
```

`tracked` 集合（由 **ck-market** 每轮 feed 计算）：

```
tracked = config_watchlists_symbols
        ∪ runtime/watchlists/user.json symbols
        ∪ ⋃_{account} rankings.json items[:800].symbol
```

### 3.3 默认自选 — `config/market/watchlists/default.yaml`

```yaml
id: default
name: 默认自选
symbols:
  - 600519.SH
  - 000001.SZ
```

### 3.4 账户 — `config/sim/accounts/{id}.yaml`

- `factors` / `combo_id` / `lane_id`：决定**打分公式**
- `universe`：算分、展示、交易共用标的池（如 `liquidity_top` 800）；见 `2026-06-14-tier1-aroon-sim-design.md`
- ~~`symbols`~~：已废弃硬编码列表；由 `universe` 动态解析

---

## 4. Runtime 产物

### 4.1 目录布局

```
runtime/
├── versions.json
├── market/
│   ├── quotes.json
│   └── watchlists/
│       └── user.json
├── scores/{account_id}/
│   ├── latest.parquet      # 全 A 最新一轮 (symbol, score, date, ...)
│   ├── rankings.json       # 预计算 Top N ≤ 800
│   └── meta.json           # scored_at, universe_size, interval_min
└── sim/{account_id}/
    ├── account.json
    └── trades.json
```

### 4.2 `rankings.json` 形状

```json
{
  "account_id": "trend_main",
  "scored_at": "2026-06-14T10:30:00Z",
  "universe_size": 7234,
  "top_n": 800,
  "items": [
    {
      "rank": 1,
      "symbol": "600519.SH",
      "score": 0.8234
    }
  ]
}
```

现价/涨跌 **不写入** rankings；展示时由 ck-web 读 `quotes.json` 拼接（只读合并，无排序逻辑）。

### 4.3 `versions.json` 形状

```json
{
  "updated_at": "2026-06-14T10:30:05Z",
  "quotes": {
    "version": "a1b2c3...",
    "updated_at": "2026-06-14T10:30:00Z",
    "symbol_count": 842
  },
  "watchlists": {
    "version": "d4e5f6...",
    "updated_at": "2026-06-14T09:00:00Z",
    "symbol_count": 12
  },
  "scores": {
    "trend_main": {
      "version": "789abc...",
      "scored_at": "2026-06-14T10:30:00Z",
      "universe_size": 7234,
      "rankings_count": 800
    }
  },
  "sim": {
    "trend_main": {
      "version": "def012...",
      "updated_at": "2026-06-14T10:31:00Z"
    }
  }
}
```

**Version 算法（`ck-contracts` 统一）：**

- 默认：`sha256(file_bytes)` 十六进制前 16 位
- 备选（大文件）：`sha256(f"{path}:{mtime_ns}:{size}")`

**Merge 写规则：**

1. 读现有 `versions.json`（不存在则 `{}`）
2. Patch 本域字段 + 更新顶层 `updated_at`
3. 原子写：`versions.json.tmp` → `rename`

实现：`ck_contracts.versions.bump_version(domain, payload)` — L3/L4 调用，L5 只读。

---

## 5. CLI 与调度

### 5.1 ck-sim

```bash
ck-sim score-batch [--account ID] [--all]
```

1. 从 warehouse 加载全 A 日线
2. 按账户 `factors` 算分；可选 `patch_intraday_from_quotes`
3. 写 `latest.parquet`、`rankings.json`（全 A 排序取 top_n）、`meta.json`
4. `bump_version("scores", account_id=...)`

```bash
ck-sim run ACCOUNT          # 不变；写完 account/trades 后 bump sim.{account}
```

**调度：** `deploy/launchd` 或 `ck-sim supervisor` 按 `interval_min` 触发 `score-batch`；**不依赖 Web**。

### 5.2 ck-market

```bash
ck-market feed              # 循环：tracked → fetch → merge quotes.json → bump quotes
ck-market refresh --tracked # 单次
ck-market watchlist add SYMBOL
ck-market watchlist remove SYMBOL
ck-market watchlist list
```

- `watchlist` 写 `runtime/market/watchlists/user.json` → `bump_version("watchlists")`
- `quotes.json` **merge 写**（禁止整表覆盖为单股）
- `feed` 每轮重新计算 `tracked` 并写入 `quotes.json` 元数据 `symbol_count`

### 5.3 启动脚本

`scripts/serve_trade.sh` 调整为：

1. `ck-sim score-batch --all`（或 SKIP_SCORE=1 跳过）
2. `ck-market refresh --tracked`
3. `ck-web serve`

---

## 6. ck-web HTTP（只读）

### 6.1 新增/变更

| 方法 | 路径 | 行为 |
|------|------|------|
| GET | `/api/versions` | 返回 `versions.json` 全文 |
| GET | `/api/sim/accounts/{id}/rankings` | 读 `rankings.json` + 拼 `quotes` 中现价/涨跌 |
| GET | `/api/sim/accounts/{id}/rankings/meta` | 读 `meta.json` |
| GET | `/api/market/watchlists` | merge `config/watchlists/*.yaml` + `user.json` |
| WS | `/ws?account_id=` | 每 3s 读 `versions.json`，推 digest |

### 6.2 废弃/下线

| 路径 | 处理 |
|------|------|
| `GET /api/market/watchlist`（全 A 分页扫描） | 移除或 410；由 rankings + watchlists 替代 |

### 6.3 保留

- `GET /api/market/kline/{symbol}` — warehouse 只读
- `GET /api/sim/accounts/{id}/scores` — 评分曲线
- 持仓、成交、账户 detail — 不变

---

## 7. UI 刷新契约

### 7.1 WebSocket digest（每 3s）

```json
{
  "account_id": "trend_main",
  "quotes_version": "a1b2c3...",
  "watchlists_version": "d4e5f6...",
  "scores_version": "789abc...",
  "sim_version": "def012...",
  "scored_at": "2026-06-14T10:30:00Z",
  "quotes_updated_at": "2026-06-14T10:30:00Z"
}
```

### 7.2 客户端按需拉取

| digest 变化 | 刷新区块 |
|-------------|----------|
| `watchlists_version` | 自选监控表 |
| `quotes_version` | 自选 + Top 800 现价列 |
| `scores_version` | Top 800 表（排名/评分） |
| `sim_version` | 持仓、成交、摘要卡、看分变动 |

**不自动刷新：** K 线（用户点击时请求）。

### 7.3 降级

WS 断开 → HTTP 每 30s `GET /api/versions`，同样比对 version 后按需拉。

### 7.4 Header 展示

- `scored_at` / `quotes_updated_at` 来自 digest
- 可选：`quotes.symbol_count` / `rankings_count`

---

## 8. `/trade` 页面结构

```
┌─ Header ─────────────────────────────────────────────┐
│ scored_at · quotes_updated_at · [账户▾]              │
├─ 自选监控（上）──────────────────────────────────────┤
│ 代码 名称 现价 涨跌% 评分  [K线]                     │
├─ 策略 Top 800（下，可折叠）──────────────────────────┤
│ 排名 代码 名称 现价 涨跌% 评分  [K线]                │
│ 「加自选」→ 提示: ck-market watchlist add SYMBOL     │
├─ 看分 · 评分曲线（账户驱动）─────────────────────────┤
├─ 交易 · 持仓 / 成交（账户驱动）─────────────────────┤
└────────────────────────────────────────────────────┘
```

全局账户下拉：切换 Top 800 评分来源、看分、交易区块。

---

## 9. 扩展预留

### 9.1 板块/概念（未实现）

- `rankings.json` items 可预留 `"sector_ids": null`
- 未来：`warehouse/meta/sectors.parquet` + `GET /api/market/sectors`
- feed `tracked` 逻辑不变

### 9.2 Web 自选编辑（未实现）

- 第二期可选：`ck-market serve --unix-socket` 写 watchlist
- 仍 **不** 在 ck-web 内写 runtime

---

## 10. 测试与验收

### 10.1 契约测试（ck-contracts）

- `bump_version` merge 写不丢失其他域
- version hash 确定性

### 10.2 ck-sim

- `score-batch` 对 fixture warehouse 产出 7234 行 latest + 800 行 rankings
- bump 后 `versions.scores.{account}.version` 变化

### 10.3 ck-market

- `tracked` = watchlist ∪ rankings symbols
- merge quotes 保留已有 symbol
- `watchlist add` bump `versions.watchlists`

### 10.4 ck-web

- `GET /api/versions` 透传
- WS 连接收到 digest；`scores_version` 变后客户端拉 rankings
- 移除全 A watchlist 测试，新增 rankings + watchlists 测试

### 10.5 验收场景

| ID | 场景 | 期望 |
|----|------|------|
| WM1 | score-batch 完成 | rankings 800 条；versions.scores 更新 |
| WM2 | feed 一轮 | quotes 仅 tracked；versions.quotes 更新 |
| WM3 | Web 开着，score-batch 完成 | WS digest 变 → UI 拉 rankings，无需全页轮询 |
| WM4 | Web 关闭，feed+score 运行 | 快照正常写入；再开 Web 可见最新 |
| WM5 | watchlist add CLI | user.json + versions.watchlists 更新 |

---

## 11. 迁移清单

| 现有 | 动作 |
|------|------|
| `build_market_watchlist` 全 A | 删除 |
| `GET /api/market/watchlist` | 移除 |
| `serve_trade.sh refresh --warehouse` | 改为 score-batch + refresh --tracked |
| WS `refreshAll()` | digest + 分区刷新 |
| `trade.html` 全 A 监控池 | 改自选 + Top 800 布局 |
| S11 plan 全 A 看盘描述 | 本 spec  supersede 相关段落 |

---

## 12. 实现顺序建议

1. `ck-contracts`：`versions` schema + `bump_version`
2. `ck-sim score-batch` + rankings 产出 + bump
3. `ck-market`：tracked feed、merge quotes、watchlist CLI、bump
4. `ck-web`：`/api/versions`、rankings API、WS digest、trade.html 改版
5. `serve_trade.sh` + launchd 文档更新
6. 下线旧 watchlist API + CI

---

## 13. Spec self-review

- [x] 无 TBD / 占位符
- [x] 分层与 §16 一致：算分/行情在 L3/L4，Web 只读
- [x] `versions.json` 写入方与 merge 规则明确
- [x] UI 刷新：WS digest + 按需 HTTP，非跨进程 notify
- [x] 第一期范围 bounded（无板块、无 Web 写自选）
- [x] 打分 universe（全 A）与 sim 下单 universe（账户 symbols）分离
