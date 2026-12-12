# Factor Regime Stability 设计

> **Status:** Approved (2026-06-15) → Plan: `docs/superpowers/plans/2026-06-15-factor-regime-stability.md`  
> **Branch base:** `develop`  
> **Prerequisite:** S14 factor audit; S15 research web UI (lightweight IC); existing `ck_research/regime.py`  
> **Related:** platform spec §15.10 O2/O3; roadmap R-10 (sim rolling IC — **deferred**)

## 1. 背景与动机

量化研究中常见陷阱：**全样本 IC 为正，不代表因子在各种市场环境下都有效**。因子可能在某一段行情（如趋势市）表现极好，在另一环境（如震荡市）接近失效；回测 Sharpe 好看，实盘换环境后容易「变形」。

本设计将「因子稳定性验证」三层框架落地到 ck-platform **研究侧**：

| 层 | 问题 | v1 交付 |
|----|------|---------|
| 1 | 市场环境怎么切？ | 可插拔 `regimes.yaml`；首版 ship MA20 breadth 高/低 |
| 2 | 各环境下 RankIC 如何？ | 分环境 `ic_mean` / `ic_std` / `ic_ir` / `positive_ic_ratio` |
| 3 | 组合收益与滚动稳定性？ | 实现 deferred 的 O2/O3；RS1/RS2 regime WARN |

**Brainstorm 已确认决策：**

| 维度 | 选择 |
|------|------|
| 范围 | 研究侧分析 + WARN 门禁（A+B）；sim weekly IC 监控（C）后置 |
| 门禁强度 | **A2 WARN**；**A3 hard fail 预留 TBD** |
| Regime 定义 | **R4** config 可插拔；首版 **R1** MA20 breadth |
| Lane | **L1** 仅 `trend` |
| 交付面 | **U2** CLI JSON + Web Deep-dive 扩展 |

---

## 2. 目标与非目标

### 2.1 目标

1. 对 trend lane combo 回答三个研究问题：
   - 收益 / 预测力主要来自哪类环境？
   - 换环境后还剩多少有效性？
   - 最差场景（低 breadth、滚动 IC 为负窗口）能否识别？
2. CLI 产出 `{run_dir}/analysis/regime_ic_{combo_id}.json`
3. `ck-validate` 对 O2/O3（由 stub 实现为真）及 RS1/RS2 输出 **WARN**（不阻断 promote）
4. Research Web UI Deep-dive 展示分环境 IC 表格与滚动稳定性摘要

### 2.2 非目标（v1）

- sim 账户 weekly rolling IC decay（roadmap **R-10**，本 spec 不实现）
- `small_cap` lane 分环境 IC
- Alphalens 完整 tearsheet（RUI-5 deferred）
- A3 hard fail 启用（仅预留 config 注释与 check ID）
- 波动率 / 指数趋势 regime set（R2/R3 — config 预留，代码路径复用）
- 行业中性、市值分层 IC

---

## 3. 方案选择

### 3.1 推荐：独立 `regime_ic` 模块（方案 2）

```
config/research/regimes.yaml
packages/ck-research/src/ck_research/analyze/ic.py          # 保留 daily_ic 原语
packages/ck-research/src/ck_research/analyze/regime_ic.py   # 新增
packages/ck-validate/src/ck_validate/checks/oos.py          # O2/O3 实现
packages/ck-validate/src/ck_validate/checks/regime.py         # RS1/RS2 新增
packages/ck-web/...                                           # regime-ic API + UI
```

**不采用：**

- **方案 1** — 全塞进 `ic.py`：职责膨胀，难扩展 R2/R3
- **方案 3** — Alphalens 首版：依赖重，与 percentile scoring / rolling universe 适配成本高

### 3.2 与现有 `regime.py` 的关系

| 模块 | 用途 |
|------|------|
| `ck_research/regime.py` | 回测 **执行** 过滤（`regime_filter.skip_new_buys`）；MA20 breadth 计算 |
| `analyze/regime_ic.py` | **研究诊断** — 对 `daily_ic` 贴环境标签并汇总 |

两者共用 breadth 语义（threshold 0.5、`min_symbols` 50），但职责分离：执行过滤 ≠ IC 分析。

---

## 4. Regime 配置（R4，首版 R1）

### 4.1 全局 regime catalog

**文件：** `config/research/regimes.yaml`

```yaml
version: 1
default_set: ma20_breadth_v1

sets:
  ma20_breadth_v1:
    description: "Universe MA20 breadth high/low (aligned with regime.py)"
    type: ma20_breadth
    threshold: 0.5
    min_symbols: 50
    labels:
      high: breadth_high
      low: breadth_low
```

**扩展约定（v1.1+，不改代码路径）：**

- `type: index_trend` — 指数 60 日收益 → bull / bear / range
- `type: realized_vol` — 20 日 realized vol vs 历史中位数 → vol_high / vol_low

新 set 只需在 YAML 增加条目 + lane 引用。

### 4.2 Lane 引用

**文件：** `config/research/lanes/trend/lane.yaml` 追加：

```yaml
regime_analysis:
  enabled: true
  regime_set: ma20_breadth_v1
```

非 trend lane 或未启用时，CLI 拒绝或 SKIP（不 silently 空跑）。

### 4.3 标签规则（事前固定）

对每个 IC 统计日 `t`：

1. 取当日 rolling universe（与回测一致，`rolling_weekly` Top 800）
2. 计算 universe 内「close > MA20」占比 → `breadth`
3. `breadth >= threshold` → `breadth_high`；否则 `breadth_low`
4. 有效 symbol 数 `< min_symbols` → 该日 **不** 参与分环境 IC（不计入 `n_days`）

**禁止：** 事后调整 threshold 或 cherry-pick 时间窗；阈值变更必须 bump `regimes.yaml` version 并新 run。

---

## 5. 分析管线

### 5.1 CLI

```bash
ck-research analyze regime-ic --lane trend --run-id RUN --combo-id COMBO
```

可选：`--regime-set ma20_breadth_v1`（默认读 lane config）。

### 5.2 计算流程

1. 复用 `analyze_ic` 的 price panel、factor matrix、`daily_ic`（`analyze/ic.py`）
2. 按 rebalance / 交易日序列预计算 breadth 标签（复用 `compute_ma20_breadth_series`）
3. 将 `daily_ic` 按标签分桶，每桶调用 `summarize_ic` + `positive_ic_ratio`
4. **滚动稳定性（O2 输入）：**
   - 窗口 252 交易日，步长 21 日
   - 每窗：`ic_mean`, `positive_ic_ratio`, `end_date`
5. **按年指标（O3 输入）：**
   - 优先从 combo `details/{combo_id}.json.gz` trades 聚合日收益 → 按自然年 Sharpe
   - trades 缺失 → `yearly` 段为空，O3 标 SKIP

### 5.3 产物路径

```
{CK_SSD_ROOT}/backtest/lanes/trend/runs/{run_id}/analysis/regime_ic_{combo_id}.json
```

与现有 `ic_{combo_id}.json` **并存**；不合并 schema（避免破坏 Web / LLM 已有消费者）。

### 5.4 Job runner（Web）

`ck-web` job type：`analyze_regime_ic` — subprocess 调用上述 CLI（同 `analyze_ic` 模式）。

---

## 6. JSON Schema

```json
{
  "combo_id": "tier1-aroon-oos",
  "lane_id": "trend",
  "run_id": "2026-06-14T14_32_e2e_final",
  "regime_set": "ma20_breadth_v1",
  "regime_set_version": 1,
  "factors": ["adx_14", "vol_breakout_20", "vol_price_trend", "aroon_oscillator"],
  "scoring_mode": "percentile",
  "overall": {
    "ic_mean": 0.03,
    "ic_std": 0.08,
    "ic_ir": 0.38,
    "positive_ic_ratio": 0.58,
    "n_days": 480
  },
  "by_regime": {
    "breadth_high": {
      "ic_mean": 0.05,
      "ic_std": 0.07,
      "ic_ir": 0.71,
      "positive_ic_ratio": 0.65,
      "n_days": 280
    },
    "breadth_low": {
      "ic_mean": -0.01,
      "ic_std": 0.09,
      "ic_ir": -0.11,
      "positive_ic_ratio": 0.45,
      "n_days": 200
    }
  },
  "rolling": {
    "window_days": 252,
    "step_days": 21,
    "summary": {
      "median_positive_ic_ratio": 0.55,
      "min_positive_ic_ratio": 0.32,
      "pct_windows_ic_mean_positive": 0.62
    },
    "windows": [
      {
        "end_date": "2024-06-30",
        "ic_mean": 0.02,
        "positive_ic_ratio": 0.55,
        "n_days": 252
      }
    ]
  },
  "yearly": {
    "2023": { "sharpe": 0.8, "ann_return": 0.12, "n_days": 242 },
    "2024": { "sharpe": -0.2, "ann_return": -0.05, "n_days": 238 }
  }
}
```

**`positive_ic_ratio`：** 该桶内 `daily_ic > 0` 的交易日占比。

---

## 7. Validate 检查（A2 WARN，A3 预留）

### 7.1 检查清单

| ID | 原状态 | v1 规则 | 默认结果 |
|----|--------|---------|----------|
| **O2** | deferred PASS | 12m 滚动窗 `median(positive_ic_ratio) < 0.50` | WARN |
| **O3** | deferred PASS | OOS/全样本按年 Sharpe：负年占比 `> 0.50` | WARN |
| **RS1** | 新增 | 任一 regime bucket `ic_mean < 0` 且 `n_days >= 60` | WARN |
| **RS2** | 新增 | 全样本 `positive_ic_ratio < 0.52` | WARN |

阈值可覆盖：`config/validate/regime_stability.yaml`（可选，默认可 inline 在 check 模块常量）。

### 7.2 Artifact 缺失

`regime_ic_{combo_id}.json` 不存在 → O2/O3/RS1/RS2 状态 **SKIP**，detail 提示 `run: ck-research analyze regime-ic ...`。

SKIP 不计入 PASS；audit 摘要展示 skip 计数。

### 7.3 与 `defaults.yaml` 集成

现有：

```yaml
warn_on: [O2, O3, O7]
fail_on: [T1, T2, L1, D1, S1, O6]
```

追加：

```yaml
warn_on: [O2, O3, O7, RS1, RS2]
```

**A3 TBD — hard fail 预留（v1 仅注释，不启用）：**

```yaml
# When calibrated (A3):
# fail_on: [T1, T2, L1, D1, S1, O6, RS1, O2]
# promotion_requires: pass  # unchanged
```

`apply_gate` 现有语义：`fail_on` 中的 ID 才会把 WARN 升格为 FAIL。

### 7.4 Audit 报告

`summary.html` / `summary.json` 增加 regime stability 段：各 check 状态 + `by_regime` 摘要（ic_mean 最高的 regime vs 最低）。

---

## 8. Web Deep-dive（U2）

### 8.1 API

```
GET /api/research/lanes/{lane_id}/runs/{run_id}/combos/{combo_id}/regime-ic
```

实现：`ck_web/research_readers.load_regime_ic_analysis` — 镜像 `load_ic_analysis`。

404 when JSON missing（前端提示「Run analyze regime-ic」）。

### 8.2 UI（combo Deep-dive IC 区下方）

| 元素 | 内容 |
|------|------|
| 表格 | columns: regime, ic_mean, ic_ir, positive_ic_ratio, n_days |
| 对照行 | overall（与 by_regime 对比） |
| Badge | O2/O3/RS1/RS2 WARN 摘要（读最近一次 audit 或客户端 threshold） |
| 折线图 | rolling `positive_ic_ratio` vs `end_date`（ECharts，与 daily_ic 同级） |

**非目标：** 复杂 heatmap、Alphalens 导出按钮。

### 8.3 LLM advise 上下文（可选增强）

`ck_research/llm/advise.py` 可读取 `by_regime` 注入 prompt（实现 plan 中 optional task；非 v1 阻塞）。

---

## 9. 架构约束

| 约束 | 说明 |
|------|------|
| `ck-web` 零 import `ck-research` | 只读 JSON；重计算 subprocess |
| trend lane only v1 | 其他 lane CLI exit 2 + message |
| 不修改 promote 硬条件 | v1 WARN only；O6/L1 等不变 |
| 复用 `regime.py` breadth | 禁止第二套不一致的 MA20 逻辑 |

---

## 10. 测试与验收

| ID | 类型 | 场景 | 通过标准 |
|----|------|------|----------|
| RB-RS1 | unit | 合成 panel：高 breadth 日 IC 全正、低 breadth 全负 | `by_regime` 分离；RS1 WARN on low bucket |
| RB-RS2 | unit | 全样本 positive_ic_ratio = 0.40 | RS2 WARN |
| RB-O2 | unit | 滚动窗 median positive ratio < 0.5 | O2 WARN |
| RB-O3 | unit | 2 年中 2 年 Sharpe 负 | O3 WARN |
| RB-CLI | contract | fixture run + tier1 combo | JSON schema valid；overall.n_days > 0 |
| RB-WEB | web | GET regime-ic | 200 + by_regime keys |
| RB-MAN | manual | tier1-aroon-oos on e2e_final run | 低 breadth ic_mean ≤ 高 breadth（趋势因子预期） |

**CI：** 上述 unit/contract/web 入 `scripts/ci.sh` pytest；manual 记录在 TASK-LEDGER。

---

## 11. 路线图

| 阶段 | 内容 |
|------|------|
| **v1（本 spec）** | R1 breadth + regime_ic CLI + O2/O3/RS WARN + Web 表格 |
| **v1.1** | `regimes.yaml` 增加 `index_trend_v1` set |
| **A3 TBD** | 阈值校准后 RS1/O2 → `fail_on` |
| **C（R-10）** | sim weekly rolling IC on promoted combo |

**Platform spec 映射：** 充实 §15.10 O2/O3；新增 RS* 检查 ID 需在 platform spec changelog 注明（implementation plan 任务）。

---

## 12. 参考

- 轻量 IC：`packages/ck-research/src/ck_research/analyze/ic.py`
- Regime 执行过滤：`packages/ck-research/src/ck_research/regime.py`
- A/B 脚本：`scripts/trend_regime_ab_compare.py`
- Validate gate：`config/validate/defaults.yaml`
