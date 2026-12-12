# Research Web UI 设计

> **Status:** Approved (2026-06-14) → Plan: `docs/superpowers/plans/2026-06-14-research-web-ui.md`  
> **Branch base:** `develop`  
> **Prerequisite:** S14 research factor audit complete; existing `/research`, `/compare` thin pages  
> **Reference (read-only):** `quant-engine/quant_engine/auto_research/explorer.py` (DeepSeek)

## 1. 背景与目标

### 1.1 用户工作流（已确认）

1. 选择 **Lane（策略）** → 选择 **Run（历史记录）**
2. 查看当前回测 **Period / IS / OOS** 时间范围
3. 浏览 **每个 combo** 的测试结果；按 Sharpe、年化、最大回撤排序；支持多选
4. **对比** 选中的 combo（指标并排 + 净值曲线叠加）
5. 点击 combo 进入 **二级 Deep-dive 面板**：统计诊断 + DeepSeek 顾问 → 用户勾选 → 批量 **deep_dive** 回测

**使用习惯：** 主要在同一 Run 内翻 combo；跨 Run 对比为次要路径。

### 1.2 架构约束（不可违反）

| 约束 | 说明 |
|------|------|
| `ck-web` 零 import `ck-research` / `ck-data` ingest | 仅依赖 `ck-contracts`；读 SSD/runtime；重计算 subprocess 触发 CLI |
| 数据在 `CK_SSD_ROOT` | `backtest/lanes/{lane}/runs/` |
| Web 不绑 ingest / 回测 lifespan | 与 platform spec §16 一致 |
| LLM 密钥 | `DEEPSEEK_API_KEY` in `.env`（与 quant-engine 相同变量名；不 commit） |

### 1.3 现状差距

| 能力 | 现状 | 目标 |
|------|------|------|
| Research UI | `/research` Run 列表；无 combo 表 | 主从分栏 + 虚拟滚动表 |
| 指标 | Worker 仅 `total_return`, `total_trades` | Sharpe、年化、MaxDD；IS/OOS 分段 |
| 对比 | `/compare` Run 级摘要 | Combo 底部抽屉 + Run modal（次要） |
| Deep-dive | CLI only | Web 面板 + batch job |
| LLM | 无 | DeepSeek（可插拔 provider） |
| IC | 无 | 轻量 IC + 分位 spread；**Alphalens 完整版 TBD** |
| 权重 | 等权 `composite_signal` | IS 上网格 optimize；展示 OOS 不参与搜索 |

---

## 2. 方案选择

### 2.1 实现路径（已批准）

**薄 Web + Research CLI Job**（同现有 `POST .../audit` 模式）：

- `ck-web`：只读 API + HTML/JS + ECharts
- `ck-research`：metrics、IC、optimize、LLM、deep_dive batch
- 长任务：`runtime/research/jobs/{job_id}.json` 轮询

不采用：Web 内嵌 pandas 研究逻辑；独立 Research API 常驻进程。

### 2.2 UI 布局（已批准：C 主从分栏）

**Route:** `GET /research`（单页 SPA 式 JS，模板 inline，风格对齐 `/trade`）

```
┌──────────────┬─────────────────────────────────────────────┐
│ Lane / Run   │  Period │ IS │ OOS  （manifest + yaml）    │
│ 树形列表      ├─────────────────────────────────────────────┤
│              │  Combo 表（虚拟滚动 / 服务端分页排序）          │
│  trend       │  ☑ 多选 · IS/OOS 双列指标 · 列头排序          │
│   ├ run A    │                                             │
│   └ run B    ├─────────────────────────────────────────────┤
│  small_cap   │  ▲ 底部抽屉：对比 N 个 combo                  │
└──────────────┴─────────────────────────────────────────────┘
  行点击 → 右侧滑出 Deep-dive 面板（同页，不路由跳转）
```

**对比交互（已批准）：** 底部 Compare Drawer — 指标并排表 + ECharts 净值曲线叠加（两者都要）。

**跨 Run 对比（次要）：** 顶栏「Run 对比」→ Modal：两 Run 摘要 + top-5 combo diff + audit status。

---

## 3. 数据模型

### 3.1 已有 SSD 布局

```
{CK_SSD_ROOT}/backtest/lanes/{lane_id}/runs/{run_id}/
  manifest.json
  results.parquet
  details/{combo_id}.json.gz
```

### 3.2 `manifest.json` 扩展（向后兼容）

Run 详情 API 合并以下来源：

- `manifest.json`：`window_start`, `window_end`, `mode`, `combos`, `validation_status`
- Lane grid yaml `selection_window`：`train_start`, `train_end`, `oos_start`, `oos_end`（若 manifest 未冗余存储则从 config 读路径写在 manifest 快照或 API 层 merge）

响应示例字段：

```json
{
  "run_id": "2026-06-14T14_32_e2e_final",
  "lane_id": "trend",
  "mode": "e2e_final",
  "period": { "start": "2025-01-01", "end": "2026-06-12" },
  "is": { "start": "2025-01-01", "end": "2025-06-30" },
  "oos": { "start": "2025-07-01", "end": "2026-06-12" },
  "n_combos": 715,
  "validation_status": "pass"
}
```

### 3.3 `results.parquet` 列（enrich 后）

| 列 | 说明 |
|----|------|
| `combo_id`, `strategy_id`, `factors`, `scoring_mode` | 已有 |
| `sharpe`, `ann_return`, `max_dd`, `total_trades` | 全周期 |
| `is_sharpe`, `is_ann_return`, `is_max_dd` | IS 窗口 |
| `oos_sharpe`, `oos_ann_return`, `oos_max_dd` | OOS 窗口 |

旧 Run 无 enrich 列：UI 显示「待 enrich」+ 触发 job；排序降级为 `total_return`。

### 3.4 新增分析产物

| 路径 | 内容 |
|------|------|
| `{run_dir}/analysis/ic_{combo_id}.json` | 轻量 IC 报告 |
| `{run_dir}/analysis/weights_{combo_id}.json` | 网格 optimize 结果 |
| `runtime/research/jobs/{job_id}.json` | 异步 job 状态 |
| `runtime/research/llm/{job_id}.json` | DeepSeek advise 结构化输出 |

### 3.5 Job 状态 JSON

```json
{
  "job_id": "uuid",
  "type": "llm_advise | deep_dive_batch | weight_optimize | enrich_run | enrich_ic",
  "status": "pending | running | done | failed",
  "created_at": "ISO8601",
  "params": {},
  "result": {},
  "error": null
}
```

---

## 4. Web API

所有 handler 在 `ck-web`；读取 `StoragePaths.from_env()` 与 `resolve_local_path`；**禁止** `import ck_research`。

### 4.1 只读

| Method | Path | 说明 |
|--------|------|------|
| GET | `/api/research/lanes` | 已有 |
| GET | `/api/research/lanes/{lane}/runs` | 扩展：`window_start`, `window_end`, `created_at` |
| GET | `/api/research/lanes/{lane}/runs/{run_id}` | Run 详情 + period/is/oos |
| GET | `/api/research/lanes/{lane}/runs/{run_id}/combos` | 分页 `offset`, `limit`；排序 `sort`, `order` |
| GET | `/api/research/lanes/{lane}/runs/{run_id}/combos/{combo_id}` | detail + factors + metrics |
| GET | `/api/research/lanes/{lane}/runs/{run_id}/combos/{combo_id}/equity` | 净值序列（自 trades 或日频 reconstruct） |
| GET | `/api/research/lanes/{lane}/runs/{run_id}/combos/{combo_id}/ic` | IC JSON；404 → 未计算 |
| GET | `/api/research/lanes/{lane}/runs/compare` | `run_a`, `run_b` Run 级对比 |
| GET | `/api/research/jobs/{job_id}` | job 状态 |

### 4.2 写 / 触发（subprocess）

| Method | Path | 说明 |
|--------|------|------|
| POST | `/api/research/jobs` | body: `{ "type", "lane_id", ... }` → spawn `ck-research` / `.venv/bin/python -m ck_research` |
| POST | `/api/research/lanes/{lane}/runs/{run_id}/audit` | 已有 |

Job 启动模式对齐 `trigger_audit`：同步写 job pending → subprocess 后台或 blocking 依 type；>5s 任务必须 async + 轮询。

---

## 5. ck-research 后端扩展

### 5.1 指标 — `ck_research/metrics.py`

- 输入：trades 或日频 portfolio value
- 输出：`sharpe`（252 日化）、`ann_return`、`max_dd`
- `enrich_run` CLI：读已有 `results.parquet` + `details/*.json.gz`，补列后 **atomic replace** 同路径 `results.parquet`（先写 `results.parquet.tmp` 再 rename）

**IS/OOS 分段：** 从 manifest/`selection_window` 取界；对每 combo 切 trades 或重跑 `evaluate`（实现选 cheaper：有 trades 则切分净值；否则双窗口 evaluate）。

### 5.2 轻量 IC — `ck_research/analyze/ic.py`

**Scope（首版）：**

- 对 combo 合成信号（与回测一致的 raw composite）计算日频 Spearman IC vs 1-day forward return
- 汇总：`ic_mean`, `ic_std`, `ic_ir`（mean/std）
- 可选：`quintile_spread`（top quintile − bottom quintile mean forward return）

**非目标（首版）：** 行业中性、市值分层、turnover 全套 tearsheet。

输出 `{run_dir}/analysis/ic_{combo_id}.json`；供 Web ECharts（IC 时序可选）与 LLM prompt。

### 5.3 Alphalens 完整集成 — **TBD（后续 Wave）**

> **Status: TBD** — 列入 roadmap，首版不实现。

| 项 | 说明 |
|----|------|
| 动机 | 正式因子研报、tearsheet export、与 quant 社区工具链对齐 |
| 范围（待定） | Alphalens `create_full_tear_sheet` 等价或 wrapper；需适配 percentile scoring、A股 calendar、universe_by_date |
| 依赖 | 评估 `alphalens-reloaded` 与 pandas 2.x 兼容性；可能独立 optional extra `[research-alphalens]` |
| 触发 | CLI `ck-research analyze alphalens --combo-id ...` + Web「导出 Alphalens 报告」按钮 |
| 前置 | 轻量 IC 稳定；factor matrix materialize（R-08）降低重复计算 |
| 验收 | 待定：与 quant-engine 参考报告 visual diff 或 IC mean ± tolerance |

首版 Deep-dive 面板 IC 区使用 **§5.2 轻量 IC**；UI 预留「完整 Alphalens 报告（即将推出）」disabled 或 TBD 文案。

### 5.4 权重 Optimize — `ck_research/optimize/weights.py`

- 扩展 `composite_signal` → `weighted_composite(factor_values, weights)`
- Simplex 网格：3–4 因子，步长 **0.1**，权重和 = 1，各 w ≥ 0
- **目标函数：IS Sharpe 最大化**
- **OOS Sharpe 仅展示**，不参与搜索（UI + spec 明示，防过拟合）
- 输出 best weights + IS/OOS metrics vs 等权 baseline

CLI: `ck-research optimize weights --lane --combo-id --run-id`

### 5.5 边际贡献（确定性）

Deep-dive 面板统计层（无 LLM 也可展示）：

- Leave-one-out：逐因子移除，delta Sharpe
- 候选 +1 因子：lane factor pool 中未用因子 top-3（按 KB 或启发式），一键加入 deep_dive 候选列表

### 5.6 Deep-dive batch

扩展现有 `deep_dive.py`：

- `ck-research deep-dive --lane --base-combo-id --add-factors rsi_14,momentum_20`
- 串行或 workers；结果 append KB + 可选 link 回 base combo UI

---

## 6. LLM 顾问（DeepSeek，可插拔）

### 6.1 配置

**文件:** `config/research/llm.yaml`

```yaml
provider: deepseek   # deepseek | openai | ollama | off
deepseek:
  base_url: https://api.deepseek.com
  model: deepseek-chat
  max_retries: 3
```

**环境变量:** `DEEPSEEK_API_KEY`（document in `config/env/.env.example`）

### 6.2 移植来源

Port `quant-engine/quant_engine/auto_research/explorer.py` → `ck_research/llm/deepseek.py`：

- OpenAI SDK + `base_url` + `response_format: json_object`
- Retry、JSON parse fallback、factor sanitize（`ck_research` factor catalog）
- **不 port** seed/evolve 全自动 loop 进 Web；Web 仅用 **`advise`** 场景

### 6.3 Advise prompt 输入

- combo factors、scoring_mode
- IS/OOS metrics（enriched）
- 轻量 IC 摘要
- leave-one-out marginal deltas
- lane 可用 factor pool（catalog 交集）

### 6.4 Advise 输出 schema

```json
{
  "weight_notes": [
    { "factor": "adx_14", "suggestion": "reduce", "reason": "..." }
  ],
  "add_factors": [
    { "factor": "rsi_14", "rationale": "...", "priority": 1 }
  ],
  "avoid_patterns": ["..."]
}
```

### 6.5 交互（已批准）

- LLM **只建议**；用户勾选 `add_factors` → `POST /api/research/jobs` type=`deep_dive_batch`
- LLM 不可用：统计层正常；顾问区 disabled + 配置提示
- Provider `off`：隐藏顾问区块

### 6.6 后续 provider

`llm.yaml` `provider: ollama | openai` — 接口 `LLMAdvisor` protocol；首版仅实现 `deepseek`。

---

## 7. 前端要点

### 7.1 技术栈

- 同 `/trade`：inline HTML + CSS variables + vanilla JS + ECharts CDN
- 导航链接：Dashboard · Trade · **Research** · Compare · Sim

### 7.2 Combo 表

- 列组：**Combo ID / Factors / IS(Sharpe·Ann·MaxDD) / OOS(Sharpe·Ann·MaxDD) / Audit**
- 服务端排序 + 分页（默认 `limit=100`）；客户端虚拟滚动可选
- 多选 checkbox → 更新底部抽屉

### 7.3 底部 Compare Drawer

- 展开：指标 table + 归一化净值 ECharts（起点 1.0）
- 最多 **4** combo 同屏（可配置）
- 关闭抽屉保留 Run 表选择状态

### 7.4 Deep-dive 滑出面板

| 区块 | 内容 |
|------|------|
| 概览 | factors、scoring_mode、IS/OOS 指标 |
| 边际贡献 | bar chart leave-one-out |
| 轻量 IC | ic_mean, ic_ir, quintile_spread；链 ECharts |
| Alphalens | **TBD** placeholder |
| 权重 | 等权 vs 网格最优；「Optimize」按钮 → job |
| LLM 顾问 | DeepSeek 建议；checkbox → batch deep_dive |
| 历史 | 同 base_combo_id 的 deep_dive runs 列表 |

---

## 8. 交付分期（Scope C）

| Phase | ID | 交付 |
|-------|-----|------|
| 1 | RUI-1 | 分栏 UI、Run 树、combo 表、排序、分页、底部对比抽屉（依赖 enrich 指标 CLI） |
| 2 | RUI-2 | IS/OOS 双列、Deep-dive 统计面板（marginal + IC 轻量）、batch deep_dive job |
| 3 | RUI-3 | DeepSeek advise job + 面板集成 |
| 4 | RUI-4 | 权重 grid optimize + Run 对比 modal |
| TBD | RUI-5 | **Alphalens 完整 tearsheet**（§5.3） |

---

## 9. 错误处理

| 场景 | HTTP / UI |
|------|-----------|
| SSD 未挂载 | 503 + 挂载提示 |
| Run 不存在 | 404 |
| 未 enrich | 200 + `_meta.enrich_status: pending`；CTA 触发 enrich job |
| Job 失败 | job JSON `status: failed` + error message |
| DeepSeek 失败 | 顾问区 error；不影响统计层 |
| combo > 4 对比 | UI 禁止或截断并提示 |

---

## 10. 测试与验收

| 项 | 命令 / 标准 |
|----|-------------|
| CI | `bash scripts/ci.sh` 全绿 |
| Web routes | `packages/ck-web/tests/test_research_routes.py` mock parquet |
| Metrics | unit tests 已知 trades → sharpe/max_dd |
| IC 轻量 | fixture panel → ic_mean 范围断言 |
| LLM | mock OpenAI client；无 key 时 skip integration |
| Contract | ck-web import matrix 无 ck_research |
| Manual | 715 combo run 分页 <2s；选 2 combo 抽屉曲线；deep_dive job 完成 KB 可见 |

---

## 11. 非目标

- Web 内启动 grid 全量回测（仍用 CLI / launchd）
- vnpy / Qlib 集成
- 实时 WS 推送回测进度（可读 `runtime/research/lanes/{lane}/progress.json` 只读展示为 optional）
- LLM 自动无人值守 evolve loop（仅 advise + 人工确认）

---

## 12. 参考

- Platform decouple spec §3 L5 ck-web 隔离
- `docs/superpowers/specs/2026-06-14-research-factor-audit-design.md`
- `docs/superpowers/plans/2026-06-14-trade-dashboard-ui.md`（UI 模式）
- quant-engine `DeepSeekExplorer`（read-only port 源）

---

## Changelog

| Date | Note |
|------|------|
| 2026-06-14 | Initial design from brainstorming: layout C, compare drawer, IS/OOS dual columns, DeepSeek advise, lightweight IC + grid weights, Alphalens TBD |
