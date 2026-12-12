# 回测层因子库与三层架构验收设计

> **Status:** Approved for planning (2026-06-14)  
> **Scope:** ck-research 因子库对齐 quant、Combo KB、回测池、research→sim 晋升中间层  
> **Prerequisite:** quant-engine 只读参考（`~/Projects/quant-engine`）；不 runtime import `quant_engine`

## 1. 背景与问题

### 1.1 目标架构（用户确认的三层模型）

与 quant-engine 及 ck-platform spec §7 一致：

```
L1  总因子库          factor_hub / ck-research/factors
         ↓
L2  因子组合 KB       kb.parquet（combo_id + strategy_id + factors[]）
         ↓
L3  回测池            grid 全组合滚动 + deep_dive 深挖 + 多进程
         ↓
中间层  晋升嫁接       audit PASS → ComboSnapshot → sim account yaml + promotions.json
         ↓
L4  模拟盘            ck-sim 只读账户配置，零 import ck-research
```

**核心隔离原则（方案甲，已批准）：**

- **因子公式唯一实现库**：`ck-research/factors/`（从 quant `factor_hub` port）
- **sim 不 import research**；晋升时写入 **冻结快照**（`config/sim/accounts/*.yaml` + `factor_formula_hash`）
- sim 保留独立 `score.py` 实现；CI golden parity 保证与 research/catalog hash 一致
- research 改测试标的、改 grid、改因子库 **不得** 改变已晋升 sim 账户行为

### 1.2 现状差距

| 层级 | quant-engine | ck-platform 现状 |
|------|--------------|------------------|
| L1 总因子库 | `factor_hub/library/*`，expand 后 ~100+ 具名因子 | research 6 个占位；sim 在 `score.py` 重复 tier1 四因子 |
| L2 Combo KB | `FactorKB` → `kb.parquet` | `LaneContext.kb_path` 已预留，**无 KB 读写** |
| L3 回测池 | grid + `run_deep_dive` + workers | `run_grid_baseline` / `run_oos` 有；无 deep_dive、grid 不写 KB |
| 中间层 | 人工改 `settings.yaml` sim_trading | `promotions.json` + `trend_main.yaml`；tier1 为手工对齐 + 信任 quant OOS |
| 打通 | 未知因子在 seed 阶段过滤 | `BacktestWorker.compute_factors` **静默 skip** 未注册因子 |

### 1.3 本次验收范围

| 做 | 不做 |
|----|------|
| 全库 catalog diff（quant vs ck） | 167 因子全量数值 parity |
| Phase A→B parity 子集（生产 combo + trend_seed） | 重跑 quant 完整 OOS grid |
| KB / grid / promote 契约测试与 CLI 规格 | 新建 `ck-factors` 共享包（方案乙） |
| sim/research import 隔离与快照晋升门禁 | sim 改为只读 scores、不算因子（方案丙） |

---

## 2. 方案甲：组件与数据流

### 2.1 包职责

| 包 | 职责 |
|----|------|
| `ck-research/factors` | **唯一因子公式实现**；按 lane 注册池 |
| `ck-research/kb` | FactorKB port；grid/deep_dive 结果写入 |
| `ck-research/runner` | grid / oos / deep_dive 编排 |
| `ck-contracts` | `ComboSnapshot`、`FactorCatalogEntry`、`PromotionRecord` JSON Schema |
| `ck-validate` | run 后 audit；晋升前 PASS 门禁 |
| `ck-sim` | 读 `config/sim/accounts/*.yaml`；独立 scoring；**禁止** import ck-research |
| `runtime/audit/promotions.json` | 晋升审计链 |

### 2.2 晋升数据流（中间层）

```text
ck-research run --lane trend --mode grid_baseline
  → SSD/backtest/lanes/trend/runs/{run_id}/
  → runtime/research/lanes/trend/kb.parquet  (update metrics)

ck-validate audit --lane trend --run-id {run_id}
  → SSD/audit/...  (PASS required)

ck-research promote export \
  --lane trend --combo-id tier1-aroon-oos --run-id {run_id} \
  --account trend_main --audit-report {path}
  → config/sim/accounts/trend_main.yaml  (frozen snapshot)
  → runtime/audit/promotions.json         (append entry)

ck-sim supervisor
  → 只读 trend_main.yaml；formula_hash 不匹配则 WARN 并拒绝 score-batch
```

**ComboSnapshot（写入 sim account yaml 的契约字段）：**

```yaml
combo_id: tier1-aroon-oos
lane_id: trend
strategy_id: trend
factors: [adx_14, vol_breakout_20, vol_price_trend, aroon_oscillator]
factor_formula_hash: "<16-char hex from ck-contracts>"
universe: { ... }          # 与 research lane 一致，晋升时冻结
scoring_mode: percentile     # sim 专用；research 用 raw mean + rank（文档化差异）
promoted_from_run_id: "..."
promoted_at: "ISO8601"
```

### 2.3 因子 Catalog（方案 C）

**产物：** `tests/fixtures/factor_catalog.json`（CI 生成并与 committed baseline diff）

**数据源（只读扫描，ck 运行时零 import quant_engine）：**

- quant：`quant_engine/factor_hub/registry` expand 后全量名 + `availability.py` 分类
- ck-research：`FACTOR_REGISTRY` + `LANE_FACTOR_POOLS`
- ck-sim：`_factor_series` 已实现分支名

**每条记录：**

```json
{
  "name": "adx_14",
  "category": "trend",
  "quant_status": "runnable",
  "ck_research": true,
  "ck_sim": true,
  "parity_tier": "A",
  "lane_pools": ["trend"]
}
```

**quant_status 枚举：**

- `stub` — quant `STUB_FACTORS`；ck 缺失 **不算缺陷**
- `market_wide` — 需全市场 panel；本期不 port
- `limit_status` — 需 `_limit_status` 列；可 port 但单独标注
- `runnable` — 可在 per-symbol daily OHLCV 上计算

**parity_tier：**

- `A` — 生产 + validation combo 因子；research **和** sim 必须实现；数值 parity 门禁
- `B` — quant `auto_research.trend_seed.extra_factors` + small_cap 基本面 runnable 子集；research 必须实现
- `none` — 仅 catalog 记录，不阻塞 CI

**CI 门禁：**

- catalog 行数 = quant expand count（防漏扫）
- 所有 `parity_tier=A`：`ck_research=true` 且 `ck_sim=true`
- 所有 `parity_tier=B`：`ck_research=true`

### 2.4 Parity 数值测试（A → B）

#### Phase A（第一期硬性门禁）

**因子：** `adx_14`, `vol_breakout_20`, `vol_price_trend`, `aroon_oscillator`

**Combo 清单（quant 来源）：**

| combo_id | factors | 来源 |
|----------|---------|------|
| `tier1-aroon-oos` | 4 因子 | `config/sim/accounts/trend_main.yaml` ≈ validation `stack_aroon` |
| `sandbox-anchor` | 3 因子（无 aroon） | `candidates_validation.json` → `anchor` |
| `stack-aroon` | 4 因子 | validation |

**Golden 生成（离线脚本，不进入 ck runtime import 链）：**

```bash
QUANT_ENGINE_ROOT=~/Projects/quant-engine \
  uv run python scripts/gen_factor_golden.py --tier A \
  --out tests/fixtures/golden_factors_a.parquet
```

**断言：** quant vs ck-research vs ck-sim 在同一 OHLCV fixture 上 ±1e-6（或相对误差 1e-4，逐因子配置）。

#### Phase B（第二期扩面）

**trend_seed.extra_factors（7）：**

`vol_ratio_5`, `vol_ratio_20`, `vol_breakout_30`, `vol_price_trend`, `rsi_14`, `bb_position`, `atr_14`

**small_cap：** catalog 中 runnable 基本面因子（`ln_market_cap`, `pe_ttm`, …）按 lane 逐项 port。

Phase B 全绿后，才允许将 `LANE_FACTOR_POOLS.trend` 从 3 个占位因子扩到 quant seed 规模。

### 2.5 Scoring 策略 S2（已批准 2026-06-14）

tier1 设计 spec 要求两步合成（raw mean → 截面 percentile × 100）。**pinned / 将晋升 combo 必须与 sim 一致**；exploratory grid 可保留 raw 模式但禁止 promote。

#### 2.5.1 两种 scoring_mode

| mode | 合成 pipeline | 用途 | 可 promote |
|------|---------------|------|------------|
| `percentile` | ① 因子 raw 等权 mean → ② 当日 universe 截面 `percentile_rank × 100` → ③ rank / 阈值 | `pinned_combos`、已晋升 combo、tier1 回测 | **是** |
| `raw` | ① 因子 raw 等权 mean → ② 直接 cross-section rank（nlargest） | exploratory grid 搜索 | **否** |

#### 2.5.2 percentile pipeline（与 sim 对齐）

每个交易日 `t`：

1. `universe(t)` — 与 sim account yaml 相同参数（如 liquidity_top 800）
2. 对 universe 内每只股票计算 combo 因子 raw 值
3. `raw_composite = mean(factors)`（不做 per-factor z-score）
4. `score = percentile_rank(raw_composite, universe(t)) × 100`，clip [0, 100] — 与 `ck_sim.score.percentile_scores` 语义一致
5. **pinned combo 回测**：可选 sim 完整规则（weekly rebalance + `buy_score_min` / `sell_score_max`）；grid 简版至少用 step 4 后的 score 做 nlargest(top_k)

#### 2.5.3 晋升门禁（RB-F 扩展）

- `promote export` 仅当 combo `scoring_mode: percentile`
- manifest / ComboSnapshot 必须标注 `scoring_mode`
- exploratory grid 结果 `scoring_mode: raw` 可进 KB 做研究记录，**不得**写入 sim account yaml

#### 2.5.4 测试要求

| ID | 描述 |
|----|------|
| **S-S2-1** | pinned combo：research percentile score 与 sim `percentile_scores(raw_composite)` 同 fixture 一致 |
| **S-S2-2** | raw 模式 combo promote CLI exit non-zero |
| **S-S2-3** | manifest 含 `scoring_mode` |

#### 2.5.5 长期 2.0（不在 P1 范围）

因子公式迁入 `ck-contracts` DSL + codegen，消除 research/sim 手写 duplicate；可选 scoring pipeline DSL。见 plan §2.0 roadmap。

### 2.6 Factor matrix materialize（P3+，R-08）

**混合模式，非完全取代现算：**

- **写入：** `ck-research materialize --lane trend` 预计算 lane 因子池 raw 值 → `matrix.parquet` + manifest（含 `warehouse_snapshot_id`、`factor_formula_hash`）
- **读取：** `BacktestWorker.compute_factors` cache hit 则读列，miss 则现算
- **不缓存：** combo 合成、S2 percentile、成交模拟；ck-sim score-batch P3+ 仍独立现算

消除的是 **同一 grid run 内对同一因子的重复 rolling 计算**；不是把整个回测换成只读一张表。

### 2.7 交易合规与 P4 E2E 门禁（2026-06-14 补充）

**L2 已实现（research 回测）：** 涨跌停、停牌、T+1、ST 排除、佣金滑点 — 共用 `ck_contracts.execution`；`DataCleaner` 产出 `_limit_status` / `_is_st`。

**L3 audit fail_on：** T1, T2, S1, O6（见 `config/validate/defaults.yaml`）；P4 **E2E-FINAL-7b** 强制逐项 PASS。

**P4 防过拟合：** grid 选优仅在 **train 窗**（2025H1）；**E2E-FINAL-11** 对 top-N combo 在 **OOS 窗**（2025H2→）单独 evaluate + audit。

**Known deviations（E2E-FINAL-12，不阻塞 P4）：** close 同日成交；`hold_days` 未接 worker（exploratory 日调仓 vs sim weekly）；sim 未用涨跌停标记；L2/L3 因子未来函数审计 deferred。

---

## 3. 测试矩阵

### 3.1 L1 总因子库

| ID | 描述 | 位置 | 期 |
|----|------|------|-----|
| F-CAT-1 | catalog 覆盖 quant 全量因子名 | `scripts/factor_catalog_check.py` | P0 |
| F-CAT-2 | Phase A 因子 catalog 状态全 green | 同上 | P0 |
| F-PAR-A | golden parity：quant / research / sim | `tests/contract/test_factor_parity_a.py` | P0 |
| F-PAR-B | trend_seed + small_cap parity | `tests/contract/test_factor_parity_b.py` | P2 |
| F-ISO-1 | `ck-sim` 不依赖 `ck-research` | `tests/contract/test_import_isolation.py` | P0 |
| S-S2-1 | pinned combo percentile 与 sim 一致 | `tests/contract/test_scoring_s2.py` | P1 |
| S-S2-2 | raw combo 不可 promote | `packages/ck-research/tests/test_promote.py` | P1 |
| S-S2-3 | manifest 含 scoring_mode | `tests/contract/test_execution_parity.py` | P1 |

### 3.2 L2 Combo KB

| ID | 描述 | 断言 | 期 |
|----|------|------|-----|
| KB-1 | grid 完成后 KB 有新增行 | `strategy_id == lane_id` | P1 |
| KB-2 | `(strategy_id, sorted factors)` 去重 | 同 quant `_make_factors_key` | P1 |
| KB-3 | 导入 validation combo | anchor / stack-aroon 字段完整 | P1 |
| KB-4 | sim account `combo_id`+`factors` ∈ KB 或 promotion 快照 | 静态校验 | P1 |

### 3.3 L3 回测池

| ID | 描述 | 期 |
|----|------|-----|
| BT-1 | trend grid dry-run：combo 非空；含 tier1 或 `pinned_combos` | P1 |
| BT-2 | 未知因子 fail-fast（禁止 silent skip） | P1 |
| BT-3 | workers>1 与 workers=1 trades hash 一致（RB1 扩展） | P2 |
| BT-4 | deep_dive：top combo + 1 因子 → KB `source=deep_dive` | P2 |
| BT-5 | research universe 参数与 sim account yaml 一致 | P2 |
| BT-6 | mini backtest synthetic：Phase A combo `total_trades >= 1` | P0 |

### 3.4 中间层晋升

| ID | 描述 | 期 |
|----|------|-----|
| PROMO-1 | `promote export` 只写 yaml + promotions；不 import ck-research from sim | P1 |
| PROMO-2 | 改 sim yaml 不触发 research 文件变化 | P1 |
| PROMO-3 | 改 research grid 配置不影响已晋升 sim 账户（快照隔离） | P1 |
| PROMO-4 | promotion 必填：`combo_id, lane_id, run_id, audit_report_path, factor_formula_hash` | P1 |
| PROMO-5 | audit 未 PASS → promote exit non-zero | P1 |
| PROMO-6 | sim score-batch：`formula_hash` 不匹配拒绝运行 | P1 |

### 3.5 与现有门禁关系

| 现有 | 保留 | 新增 |
|------|------|------|
| E1 execution hash | ✓ | manifest 加 `factor_formula_hash` |
| RB1 重跑 trades hash | ✓ | BT-3 多进程 |
| RB2 O6 Deflated Sharpe | ✓ | — |
| RB3 promotions audit trail | ✓ | PROMO-4 |
| — | — | **RB-F**：Phase A catalog + F-PAR-A 全绿 + `scoring_mode: percentile` 才允许 promote |

---

## 4. CI 执行顺序

```bash
# scripts/ci.sh 追加
uv run python scripts/factor_catalog_check.py
uv run pytest tests/contract/test_factor_parity_a.py -q
uv run pytest packages/ck-research/tests/test_combo_runnable.py -q
uv run pytest tests/contract/test_import_isolation.py -q

# acceptance（可选 SSD）
uv run pytest tests/acceptance/test_research_promotion.py -q
```

---

## 5. 实现次序（测试驱动，非本 spec 实施内容）

测试先跑预期 **大量 FAIL**，再按序修复：

1. **P0** — port tier1 四因子到 `ck-research/factors`；catalog + F-PAR-A；`compute_factors` fail-fast
2. **P1** — FactorKB + grid 写 KB；`pinned_combos` + **S2 percentile evaluate**；`promote export` CLI；PROMO-* / S-S2-*
3. **P2** — trend_seed Phase B port；deep_dive；workers parity
4. **P3** — warehouse mini backtest acceptance（需 `CK_SSD_ROOT`）
5. **P3+** — factor matrix materialize MVP（R-08；**混合模式，非完全取代现算**）

---

## 6. 验收标准（Definition of Done）

- [ ] `factor_catalog.json` 与 quant 全量对齐；Phase A/B 门禁 green
- [ ] F-PAR-A：tier1 四因子 research = sim = quant golden
- [ ] trend lane grid 可跑 tier1-aroon-oos；结果写入 KB
- [ ] `ck-research promote export` 生成 sim yaml + promotions；sim 零 import research
- [ ] 已晋升 `trend_main` 在 research 改 grid pool 后行为不变（快照 + hash）
- [ ] `bash scripts/ci.sh` 全绿（含新增 contract tests）
- [ ] **P4 E2E-FINAL-1..12**：preflight 用户确认 → train grid → audit **7b** → OOS top-N **11** → fix loop

---

## 7. 参考

- quant factor_hub：`quant_engine/factor_hub/library/*`, `registry.py`, `availability.py`
- quant FactorKB：`quant_engine/auto_research/kb.py`
- quant validation：`data/cache/combo_research/validation/candidates_validation.json`
- ck spec §7.3 晋升流程：`docs/superpowers/specs/2026-06-13-platform-decouple-design.md`
- tier1 sim 对齐：`docs/superpowers/specs/2026-06-14-tier1-aroon-sim-design.md`
