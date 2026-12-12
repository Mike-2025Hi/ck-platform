# tier1-aroon-oos Sim 策略对齐设计

> **Status:** Approved for planning (2026-06-14)  
> **Supersedes:** `trend_main` 占位因子（`momentum_20` + `rsi_14`）；修订 watch-market §3.4 universe 语义  
> **Reference:** quant-engine `config/settings.yaml` → `sim_trading`；OOS 报告 `quant-engine/data/cache/combo_research/validation/candidates_validation.json`

## 1. 背景与目标

### 1.1 问题

ck-platform `trend_main` 当前为 bootstrap 占位：

- 因子 `momentum_20` + `rsi_14`，且 `rsi_14` 未在 `ck_sim/score.py` 实现
- 评分 raw 浮点、量纲混乱（可出现 >100）
- sim 交易硬编码 3 只股票，与看盘 Top 800 脱节
- quant-engine 生产已跑 **tier1-aroon-oos**（4 因子 + 流动性 800 + 百分位 0–100 + 周调仓 8 仓），两套系统不一致

### 1.2 目标

| 做 | 不做 |
|----|------|
| `trend_main` 完整对齐 quant **tier1-aroon-oos** | ck-research 重跑 OOS / O6 Deflated Sharpe |
| 算分 = 展示 = 交易 **同一 universe**（流动性 Top 800） | 全 A ~7000 算分后截取 Top 800 |
| 截面百分位评分 0–100 | 止损止盈（第二期） |
| 周调仓 + 分数门槛买卖 | 新因子 grid 搜索 |
| 多账户：切换账户换策略/universe | 放宽 `ck-sim → ck-research` 依赖 |

### 1.3 已确认决策（brainstorming 2026-06-14）

1. **范围**：看盘 + sim 全套对齐（非仅看盘）
2. **验证**：信任 quant 已有 OOS，直接晋升；写 `promotions.json` 引用 quant 验证报告
3. **Universe**：按账户配置；`trend_main` 用 `liquidity_top` 800；切换 Web 账户即换算法来源

---

## 2. 生产策略规格（quant 来源）

### 2.1 因子组合 `tier1-aroon-oos`

| 因子 | 含义 | 典型量纲 |
|------|------|----------|
| `adx_14` | 14 日 ADX 趋势强度 | 0–100 |
| `vol_breakout_20` | 成交量 / 20 日最大成交量 | 0–1+ |
| `vol_price_trend` | 5 日价格方向 × 量，相对 20 日均 signed volume | 比值 |
| `aroon_oscillator` | Aroon Up − Aroon Down（14 日） | −100–+100 |

**合成（回测与 sim 一致）：**

1. 四因子 **等权算术平均**（raw composite，不做 z-score）
2. 在 **universe 截面** 上对 raw composite 做 **percentile rank × 100**，clip 到 [0, 100]

### 2.2 OOS 验证摘要（quant，信任晋升依据）

| 指标 | 3f anchor | 4f stack-aroon |
|------|-----------|----------------|
| OOS Sharpe (2024-01 → 2026-06) | 0.36 | **0.73** |
| Lag-1 OOS Sharpe | 0.47 | **0.64** |
| 30bp 滑点 OOS Sharpe | 0.36 | **0.48** |

### 2.3 交易规则（quant 生产）

| 参数 | 值 |
|------|-----|
| Universe | `liquidity_top` 800，`min_avg_amount` 5000 万，`min_list_days` 60，rolling weekly |
| `max_positions` | 8 |
| `rebalance_freq` | weekly |
| `buy_score_min` | 80 |
| `sell_score_max` | 30 |
| `max_buys_per_cycle` | 3 |
| `position_ratio` | 0.18（单票目标仓位） |
| `initial_capital` | 50,000（quant）；ck-platform 默认可保留 100,000 除非显式覆盖 |

---

## 3. 分层架构

```
┌─ ck-sim score-batch（按账户）────────────────────────────────────┐
│  resolve_universe(account) → liquidity_top ~800 symbols            │
│  build_scores(4 factors) → raw composite                           │
│  percentile_rank within universe → score 0–100                     │
│  → scores/{id}/latest.parquet, rankings.json, meta.json           │
│  → bump versions.scores.{id}                                       │
└──────────────────────────────────────────────────────────────────┘
                              │
┌─ ck-sim run（按账户）────────────────────────────────────────────┐
│  读 rankings / latest；周调仓门控                                   │
│  买 score≥80；卖 score≤30；max 8 仓；max 3 买/周期                  │
│  → sim/{id}/account.json, trades.json → bump versions.sim        │
└──────────────────────────────────────────────────────────────────┘
                              │
┌─ ck-market feed --tracked ───────────────────────────────────────┐
│  tracked = ⋃账户 universe ∪ 自选 ∪ 当前持仓                       │
│  → quotes.json                                                     │
└──────────────────────────────────────────────────────────────────┘
                              │
┌─ ck-web（只读）───────────────────────────────────────────────────┐
│  GET rankings / watchlists；WS digest；账户切换换 scores 来源       │
└──────────────────────────────────────────────────────────────────┘
```

**依赖约束（不变）：**

- `ck-sim` ❌ import `ck-research` — 因子与 universe 逻辑 **移植复制** 到 `ck-sim`，用 contract test 对齐 quant 参考值
- `ck-web` 只读 runtime，不算分、不选股

---

## 4. 配置

### 4.1 账户 — `config/sim/accounts/trend_main.yaml`

```yaml
account_id: trend_main
lane_id: trend
combo_id: tier1-aroon-oos
strategy_id: trend

factors:
  - adx_14
  - vol_breakout_20
  - vol_price_trend
  - aroon_oscillator

universe:
  mode: liquidity_top
  top_n: 800
  min_avg_amount: 50000000
  min_list_days: 60
  rolling_weekly: true
  exclude_st: true

max_positions: 8
rebalance_freq: weekly
buy_score_min: 80
sell_score_max: 30
max_buys_per_cycle: 3
position_ratio: 0.18

# 不再使用硬编码 symbols — universe 动态解析
```

### 4.2 算分调度 — `config/sim/scoring.yaml`（不变）

```yaml
interval_min: 30
top_n_display: 800
patch_intraday_from_quotes: true
```

`score-batch` 的 universe **按账户** `universe` 段解析，不再使用全局 `warehouse_full_a`。

### 4.3 多账户规则

- 每账户独立 `factors` + `universe` + 交易参数
- `score-batch --all` 逐账户算分、写 `scores/{account_id}/rankings.json`
- Web 全局账户下拉切换 `account_id` → rankings / sim 区块联动

---

## 5. 实现组件

### 5.1 `ck_sim/universe.py`（新建）

从 `ck_research/rolling_universe.py` **复制** `liquidity_top_from_panel` 及辅助函数（不 import research）。

```python
def resolve_universe_symbols(account_config: dict, *, as_of: str) -> list[str]:
    """按账户 universe 配置返回标的列表。"""
```

- `mode: liquidity_top` + `rolling_weekly: true` → 以 `as_of` 为基准取 Top N
- 未来账户可扩展 `mode: symbols`（显式列表）而不改接口

### 5.2 `ck_sim/score.py`（扩展）

新增因子实现（公式对齐 quant-engine `factor_hub/library/trend.py` 与 `volume.py`）：

- `adx_14`
- `vol_breakout_20`
- `vol_price_trend`
- `aroon_oscillator`

新增：

```python
def percentile_scores(raw: pd.Series) -> pd.Series:
    """截面 percentile rank × 100，与 quant factor_scoring 一致。"""
```

`build_scores` 输出字段：

| 列 | 说明 |
|----|------|
| `symbol`, `date`, `account_id`, `combo_id`, `factors` | 不变 |
| `raw_score` | 四因子等权均值 |
| `score` | universe 内百分位 0–100（仅 score-batch 最后一步写入） |

### 5.3 `ck_sim/score_batch.py`（修订）

1. 读账户 config → `resolve_universe_symbols`
2. 分 chunk 算 `build_scores`（lookback 沿用 `lookback_days: 60`）
3. **修复**：全 chunk 合并后取 **单一全局 `last_date`**，禁止 per-chunk 混日期
4. 对 `last_date` 截面做 `percentile_scores` → 写 `score`
5. `rankings.json`：universe 内按 `score` 降序，最多 `top_n_display`（800）条
6. `meta.json` 增加 `combo_id`, `factors`, `universe_mode`

### 5.4 `ck_sim/engine.py`（修订）

| 行为 | 说明 |
|------|------|
| 标的来源 | 读 `rankings.json` / `latest.parquet`，不再用 yaml `symbols` |
| 周调仓 | `rebalance_freq: weekly`；`account.json` 持久化 `last_rebalance_date`；非调仓日跳过换仓 |
| 买入 | `score >= buy_score_min`；未持仓；`max_buys_per_cycle`；仓位 `position_ratio` |
| 卖出 | `score <= sell_score_max` 或跌出 top `max_positions` |
| 执行 | 沿用 `ck_contracts.execution`（T+1、涨跌停、盘口深度） |

### 5.5 `ck_market/tracked.py`（修订）

`load_tracked_symbols()` 扩展：

```
tracked = ⋃_{account} resolve_universe(account)
        ∪ watchlist symbols
        ∪ sim positions
        ∪ rankings top symbols（可选缓存）
```

### 5.6 晋升记录 — `runtime/audit/promotions.json`

```json
{
  "promotions": [{
    "combo_id": "tier1-aroon-oos",
    "lane_id": "trend",
    "account_id": "trend_main",
    "run_id": "quant-engine-oos",
    "audit_report_path": "quant-engine/data/cache/combo_research/validation/candidates_validation.json",
    "promoted_at": "<iso>",
    "promoted_by": "quant-oos-trust",
    "note": "OOS Sharpe 0.728; ck-validate re-run skipped per 2026-06-14 decision"
  }]
}
```

---

## 6. Runtime 产物（修订 watch-market §4）

### 6.1 `rankings.json`

```json
{
  "account_id": "trend_main",
  "combo_id": "tier1-aroon-oos",
  "scored_at": "2026-06-14T10:30:00Z",
  "universe_size": 800,
  "top_n": 800,
  "items": [
    { "rank": 1, "symbol": "600519.SH", "score": 98.5, "raw_score": 42.1 }
  ]
}
```

- `score`：百分位 0–100（UI 展示）
- `raw_score`：可选，供调试；Web 默认只显示 `score`

### 6.2 `versions.json`

`scores.{account_id}.universe_size` ≈ 800（非 7234）。

---

## 7. 测试与验收

### 7.1 单元测试

| 测试 | 验收 |
|------|------|
| 四因子 fixture vs quant 参考值 | 误差 < 1e-4（同 OHLCV 输入） |
| `percentile_scores` | 800 标的分布 0–100，max ≈ 100 |
| `resolve_universe_symbols` | Top N、min_amount、min_list_days |
| `score_batch` 日期一致性 | 无混日期；无 >100 异常分（除 clip 边界） |

### 7.2 集成验收

| ID | 场景 | 通过条件 |
|----|------|----------|
| TAS1 | `score-batch --account trend_main` | rankings 800 条；score ∈ [0,100]；meta.combo_id=tier1-aroon-oos |
| TAS2 | `ck-sim run trend_main` 调仓日 | 持仓 ≤8；买入 score≥80 |
| TAS3 | 非调仓日 run | 无换仓；市值更新 |
| TAS4 | `/trade` 切换账户 | rankings 随 account_id 变化 |
| TAS5 | `feed --tracked` | quotes 覆盖 universe 标的 |
| TAS6 | `promotions.json` | 含 tier1-aroon-oos 记录 |

### 7.3 CI

`bash scripts/ci.sh` 全绿；import isolation 不变。

---

## 8. 风险与缓解

| 风险 | 缓解 |
|------|------|
| 因子公式与 quant 漂移 | fixture parity test；文档注明参考文件路径 |
| sim / research 代码重复 | 接受（§6 隔离）；仅 4 因子，维护成本可控 |
| score-batch 首跑慢 | chunk=200；可 `SKIP_SCORE=1` 启动看盘 |
| 周调仓与 30min score-batch 频率 | 分数每 30min 更新；换仓仅 weekly |

---

## 9. 非目标（本期）

- `stop_loss_pct` / `take_profit_pct`（quant 有，第二期）
- ck-research trend lane 重跑 grid/OOS
- 板块/概念筛选
- 新账户策略编辑器 UI

---

## 10. 与 watch-market 关系

| watch-market 原设计 | 本 spec 修订 |
|---------------------|--------------|
| score-batch 全 A warehouse | **按账户 universe**；trend_main = liquidity 800 |
| §3.4 `symbols` 仅 sim 下单 | **删除**；universe 驱动 sim + 看盘 |
| rankings `universe_size` 7234 | ≈ 800 |
| 评分示例 0.8234 | 百分位 0–100 |

watch-market 其余（自选池、versions digest、WS、布局 B）不变。

---

## 11. 实现顺序建议

1. 因子 + percentile + universe（`ck_sim/score.py`, `universe.py`）+ 测试
2. `score_batch` 按账户 universe + 日期修复
3. `trend_main.yaml` 配置 + `promotions.json`
4. `engine.py` 周调仓 + 分数门槛
5. `tracked` feed 扩展
6. Web 确认 score 显示 0–100（通常无需改模板，仅数据变化）
7. 文档 `OPERATIONS.md` 更新启动说明

**下一步：** 使用 `ck-platform-writing-plans` 技能生成实现计划 `docs/superpowers/plans/2026-06-14-tier1-aroon-sim.md`。
