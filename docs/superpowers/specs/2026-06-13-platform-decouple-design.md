# 平台解耦架构设计 v2（Greenfield）

**日期**: 2026-06-13  
**版本**: v2（用户 Review 修订）  
**状态**: 设计已批准 → Implementation Plan: `docs/superpowers/plans/2026-06-13-ck-platform-greenfield.md`（本仓库）  
**前置文档**: `2026-06-06-tiered-storage-design.md`, `2026-06-02-multi-strategy-platform-design.md`

**与 v1 的关键差异**

| v1 | v2（本文） |
|----|-----------|
| 在现有 `quant-engine` 上渐进改造 | **新建独立项目**，旧仓库只作参考，**不修改现有代码** |
| 单一 `settings.yaml` 拆分 | **多配置文件、按层/按策略/按账户完全分离** |
| Phase 1「止血」快方案 | **按正确架构从零实现**，验收后打 release 分支 |
| 多策略共用 `data/auto_research` | **Research Lane**：每策略独立 KB / progress / runs / universe |

---

## 1. 背景与决策

### 1.1 旧项目问题（`quant-engine`，只读参考）

- `server.py` 上帝进程：Web + Sim + Ingest + 部分 Backtest 同进程。
- 全局 `settings.yaml`：改 `auto_research` 可能导致 Web / Sim 启动失败。
- 回测多策略共用 KB / progress / 一次加载大 panel → 互相影响、Mac OOM。
- 代码层 import 链耦合：Web import `BacktestWorker` 等研究模块。

### 1.2 v2 核心决策（已确认）

| # | 决策 |
|---|------|
| 1 | **配置文件多文件、按域拆分**，禁止「一个大 yaml 驱动所有层」 |
| 2 | **新建 Git 项目**（建议名 `ck-platform`），旧代码迁移为「参考/port」，不 patch 旧 repo |
| 3 | **不做快方案**；分层包 + 独立进程 + 契约测试，验收通过后 **`release/vX.Y.Z` 分支 + tag** |
| 4 | **层间零 import**：回测改代码不影响 Web/Sim/Ingest 的 import 链与配置加载 |
| 5 | **回测按策略 Lane 隔离**：小市值长跑时，趋势 Lane 独立 |
| 6 | **三层校验**：L1 入库清洗 + L2 各服务运行时 guard + L3 `ck-validate` 事后审计 |
| 7 | **统一日志**：SSD；单文件 500MB；每服务目录 10GB；`ck-logd` 可独立运行 |
| 8 | **Run 后提醒 audit**；晋升 sim 前 L3 PASS；**不替代** L2 引擎内 guard |
| 9 | **数据/行情进程与 Web 解耦**：日频 ingest、盘中 feed、历史 backfill 均为 **独立 CLI + OS 调度**；**禁止**像旧 `quant_engine/web/server.py` 的 `daily_data_refresh()` 那样绑在 Web lifespan |

### 1.3 非目标

- 不在 `quant-engine` 仓库内做结构性重构。
- 不追求 v1 与 v2 运行时兼容（可共用 **SSD 数据目录**，不共用 **代码与 runtime 状态**）。
- Phase 1 不接入 vnpy；Qlib 仅 ML 实验子包。

---

## 2. 新项目概览

### 2.1 仓库与 Git 流程

```
ck-platform/                 # 新 Git 仓库（可与 quant-engine 同级目录）
├── packages/
│   ├── ck-contracts/           # 唯一跨层依赖：路径契约 + JSON Schema / Pydantic
│   ├── ck-data/                # 采集 + 入库前数据清洗（DataCleaner）
│   ├── ck-validate/            # 数据质量复核 + 回测结果校验（run 后审计）
│   ├── ck-research/            # 回测 + grid + lane 管理
│   ├── ck-sim/                 # 打分 + 多账户模拟
│   ├── ck-market/              # 盘中行情 feed
│   ├── ck-logd/                # 日志空间守护（可独立 CLI，Web 可 attach）
│   └── ck-web/                 # FastAPI，只读 runtime snapshots + 日志 API
├── config/                     # 全部配置（见 §4）
├── runtime/                    # 运行时状态（gitignore；本机）
│                               # 日志根目录在 SSD：${SSD}/logs/（见 §14）
├── tests/
│   ├── contract/               # 层间契约测试
│   ├── integration/            # 多进程集成
│   └── acceptance/             # 验收套件（§10）
├── pyproject.toml              # workspace / uv / hatch monorepo
└── docs/
```

**分支策略**

| 分支 | 用途 |
|------|------|
| `main` | 已通过 acceptance 的稳定线 |
| `develop` | 日常集成 |
| `feature/*` | 功能开发 |
| `release/v0.1.0` | 验收通过后从 `develop` 切出，打 tag，**仅 bugfix** |

旧 `quant-engine`：**冻结或只收 critical fix**；新功能只在 `ck-platform` 开发。

### 2.2 与旧项目的数据关系

| 资源 | 策略 |
|------|------|
| SSD `warehouse/`、`backtest/`、`logs/` | **可共用路径**（`config/storage.yaml` 指向同 SSD） |
| 旧 `data/sim_account.json` | 一次性 import 脚本，非运行时依赖 |
| 旧 Python 模块 | 复制/改写进新包，**不** `import quant_engine` |

### 2.3 工程代码 vs 数据：放哪块盘？

**结论：源码与 venv 放 Mac 内置盘；外置 SSD 只放大体积运行数据。** 不要把 Git 仓库放进 SSD 数据目录。

```
~/Projects/ck-platform/              ← 内置 NVMe（推荐）
  packages/   config/   tests/   .venv/
  runtime/                           ← 小状态文件（lock/pid/progress），跟代码同盘

/Volumes/OWC4T/ck-platform-data/     ← 外置 SSD（CK_SSD_ROOT）
  warehouse/   logs/   backtest/   audit/
```

> 旧 quant-engine 的 `quant-data/`（minute 冷数据、archive 迁移源）**不是** ck-platform 运行时根目录。

| 内容 | 位置 | 原因 |
|------|------|------|
| **Git 仓库、packages、config、tests** | 内置盘 `~/Projects/ck-platform` | 大量小文件随机 IO；IDE/pytest/ruff 在内置 NVMe 上最快 |
| **`.venv` / uv 缓存** | 内置盘（与 repo 同级或 `~/.cache`） | 依赖安装与 import 扫描不占外置盘 |
| **`runtime/`** | 内置盘（repo 内，gitignore） | 高频小文件；与外置数据盘解耦，**拔数据盘时代码仍可启动** |
| **warehouse / logs / backtest / audit** | 外置 SSD | 体积持续增长；顺序 IO；与 tiered-storage 设计一致 |

**为何不把工程代码放外置 SSD？**

1. 外置盘（USB/TB）对小文件通常慢于内置 NVMe，索引与测试启动会拖慢开发。  
2. 数据盘拔走备份/换机时，不应带走「唯一一份源码」。  
3. 代码 + venv 通常 < 1GB；外置 4T 应留给行情、日志、回测产物。  
4. `CK_SSD_ROOT` 只表示**数据根**，不配置「代码根」——代码即 clone 时的 working directory。

**例外（内置盘空间极紧时）**

- 可将整个 repo 迁到外置 **NVMe**（非慢速 HDD），但仍与数据目录 **分目录**，例如：  
  `/Volumes/OWC4T/dev/ck-platform/` 与 `/Volumes/OWC4T/ck-platform-data/` 并列。  
- 代码备份靠 **Git remote**，不要把 repo 复制进 `warehouse/`。

**环境变量（`config/env/.env.example`）**

```bash
# 仅数据根 — 不指向源码目录
CK_SSD_ROOT=/Volumes/OWC4T/ck-platform-data

# 本机 runtime（可选，默认 repo 内 ./runtime）
CK_LOCAL_ROOT=./runtime

# 不设 CK_CODE_ROOT — 工程路径即当前 clone 目录
```

**SSD 未挂载时**：ingest / research / logd 应对 `CK_SSD_ROOT` **fail-fast** 并提示挂载；`ck-web` / CLI 帮助仍可运行（只读本地 `runtime/` 失败时降级提示）。与 `2026-06-06-tiered-storage-design.md` 一致。

---

## 3. 分层架构与隔离保证（对应需求 4、5）

### 3.1 五层模型

```
┌──────────────────────────────────────────────────────────────┐
│  L5  ck-web          只读 runtime snapshots，零研究/零交易逻辑   │
├──────────────────────────────────────────────────────────────┤
│  L4  ck-sim          多账户进程；只读 scores + quotes + wh    │
├──────────────────────────────────────────────────────────────┤
│  L3  ck-market       腾讯行情 → runtime/market/              │
├──────────────────────────────────────────────────────────────┤
│  L2  ck-data         Baostock 等 → warehouse（日频）          │
├──────────────────────────────────────────────────────────────┤
│  L1  ck-research     按 Lane 回测；只读 warehouse；写 lane 目录 │
│  L1b ck-validate     run 结束后审计；只读 run 产物 + warehouse   │
└──────────────────────────────────────────────────────────────┘
         ▲                           ▲
         │                           │
    ck-contracts              config/*（各层只读自己的文件）
    （路径 + schema，无业务逻辑）
```

### 3.2 隔离机制（四层防御）

| 层级 | 机制 | 保证什么 |
|------|------|----------|
| **包依赖** | `ck-web` 的 `pyproject.toml` **禁止**依赖 `ck-research` / `ck-data` 的实现包；仅依赖 `ck-contracts` | 回测代码编译/导入错误 **不会** 导致 Web 无法 `pip install` 或 import |
| **配置** | 各层独立 yaml；Web 启动不读取 `config/research/**` | 改 trend grid 配置 **不会** 改变 Sim 账户参数 |
| **进程** | 每层独立 CLI + 可选独立 venv | 回测 OOM **不会** 直接杀 Web 进程（仅共享 OS CPU 时变慢，见下） |
| **存储** | 各层只写自己的 `runtime/` 子树；Research 按 Lane 再分子树 | 趋势 Lane 写 progress **不会** 覆盖小市值 Lane 的 progress |

### 3.3 需求 4 评估：「改回测不影响 Web / Sim / 数据」

| 变更类型 | Web | Sim | Ingest | 结论 |
|----------|-----|-----|--------|------|
| 改 `ck-research` 回测逻辑 | ✅ 不影响 | ✅ 不影响 | ✅ 不影响 | **包隔离** |
| 改 trend Lane 的 yaml | ✅ 不影响 | ✅ 不影响* | ✅ 不影响 | *Sim 除非显式引用该 Lane 产出 combo |
| 改 `ck-web` UI | ✅ | ✅ | ✅ | ✅ 不影响 research |
| 改 `ck-data` 入库字段 | ✅ import | ⚠️ 读 warehouse 的 Sim/Research 需兼容 schema | — | **warehouse 版本化 schema**（contracts 测） |
| 同一 Mac 全 CPU 跑满 | ⚠️ 变慢 | ⚠️ 变慢 | ⚠️ 变慢 | **OS 层未隔离**；可文档建议分时段或 `nice` |

**结论（需求 4）**：在 v2 架构下，**代码与配置层面可做到互不影响**；**物理机器资源**仍共享，属运维调度问题，不是架构缺陷。

### 3.4 需求 5 评估：「小市值回测跑着，临时改趋势不受影响」

**实现：Research Lane（策略级隔离单元）**

每个 Lane = 一个独立「回测项目」，包含：

| 维度 | 小市值 Lane 示例 | 趋势 Lane 示例 |
|------|------------------|----------------|
| `lane_id` | `small_cap` | `trend` |
| 策略 | `strategy_id: small_cap` | `strategy_id: trend` |
| **Universe** | `small_cap_bottom` / 市值过滤 | `liquidity_top` + rolling weekly |
| **因子池** | FloatMV, PE_PctRank, … | adx_14, vol_breakout_20, … |
| **Grid 参数** | `config/research/lanes/small_cap/grid.yaml` | `config/research/lanes/trend/grid.yaml` |
| **KB** | `runtime/research/lanes/small_cap/kb.parquet` | `runtime/research/lanes/trend/kb.parquet` |
| **Progress** | `.../small_cap/progress.json` | `.../trend/progress.json` |
| **Runs** | `SSD/backtest/lanes/small_cap/runs/` | `SSD/backtest/lanes/trend/runs/` |
| **进程** | `ck-research run --lane small_cap` | `ck-research run --lane trend`（可第二个终端启动） |

**互不影响规则**

1. Lane 之间 **禁止** 共享 KB、progress、runs 目录（硬编码在 `LaneContext`）。
2. 改 `config/research/lanes/trend/*.yaml` **不读取** small_cap 的任何文件。
3. 两 Lane 可同时运行（Mac 内存允许时）；默认各 Lane `workers: 1`，内存 ≈ 1× panel 各 Lane 各自加载（**仍重**）→ 文档建议：**长跑 Lane 夜间跑，实验 Lane 白天短窗口**。
4. Web 展示：`GET /api/research/lanes` 聚合各 Lane 的 `progress.json`（只读，不触发计算）。

**结论（需求 5）**：✅ **配置 + 状态 + 存储路径三重隔离**；小市值进度不会被趋势新需求覆盖；并行度受 Mac 内存约束，非逻辑耦合。

---

## 4. 配置文件架构（对应需求 1）

**原则**：无根级 `settings.yaml`；每层 CLI **显式** `--config` 或固定路径；**禁止**一个进程加载其他层配置。

```
config/
├── storage.yaml                 # SSD/本机根路径；含 logs_root → ${SSD}/logs
├── data/
│   ├── ingest.yaml              # Baostock、调度、universe 默认
│   ├── sources.yaml             # akshare/tushare 开关
│   └── cleaner.yaml             # 入库清洗：ST 标记、涨跌停、NaN 策略
├── validate/
│   ├── defaults.yaml            # 校验门禁、提醒策略
│   ├── checks.yaml              # 各检查项开关与阈值
│   └── lanes/                   # 可覆盖 lane 级规则
│       ├── trend.yaml
│       └── small_cap.yaml
├── market/
│   └── feed.yaml                # 腾讯 API、刷新间隔
├── sim/
│   ├── defaults.yaml            # 全局默认：commission、slippage
│   └── accounts/
│       ├── trend_main.yaml
│       └── mr_paper.yaml
├── research/
│   ├── defaults.yaml            # workers 上限、baseline 日期
│   └── lanes/
│       ├── small_cap/
│       │   ├── lane.yaml        # strategy_id, universe, top_k, rebalance
│       │   ├── grid.yaml        # grid_min/max_factors, pool whitelist
│       │   └── oos.yaml         # OOS train_end, slippages（样本外，非 ck-validate）
│       └── trend/
│           ├── lane.yaml
│           ├── grid.yaml
│           └── oos.yaml
├── web/
│   └── server.yaml              # host, port, push_interval, runtime_root
├── logd/
│   └── quota.yaml               # 10GB/服务、reclaim 1GB、scan 间隔
└── env/
    └── .env.example             # CK_SSD_ROOT, CK_LOCAL_ROOT（见 §2.3）
```

**加载规则**

| 进程 | 读取的配置 | 禁止读取 |
|------|-----------|----------|
| `ck-web` | `web/server.yaml`, `storage.yaml` | `research/**`, `sim/accounts/**` |
| `ck-sim` | `sim/**`, `storage.yaml` | `research/**` |
| `ck-data ingest` | `data/**`, `storage.yaml` | `research/**`, `sim/**` |
| `ck-research --lane X` | `research/defaults.yaml`, `research/lanes/X/**`, `storage.yaml` | `sim/**`, `web/**` |
| `ck-logd serve` | `logd/quota.yaml`, `storage.yaml` | `research/**`, `sim/**`, `web/**` |
| `ck-validate audit` | `validate/**`, `storage.yaml`, `research/lanes/{lane}/lane.yaml` | `sim/**`, `web/**` 写逻辑 |

配置校验：启动时用 Pydantic 模型校验；**失败只影响当前进程**。

---

## 5. Runtime 目录契约

```
runtime/                                    # gitignore
├── market/                                 # ck-market 写
├── scores/                                 # ck-sim score job 写
│   └── {account_id}.*
├── sim/                                    # ck-sim 写
│   └── {account_id}/
├── ingest/                                 # ck-data 写
│   └── last_refresh.json
└── research/
    └── lanes/
        ├── small_cap/
        │   ├── progress.json
        │   ├── heartbeat.json
        │   ├── pending_validation.json   # 待校验 run 列表（research 写）
        │   └── kb.parquet
        └── trend/
            └── ...
```

SSD（来自 `storage.yaml`）：

```
${SSD}/warehouse/          # 共享只读（ingest 写，research/sim 读）
${SSD}/backtest/lanes/{lane_id}/runs/
${SSD}/audit/lanes/{lane_id}/           # ck-validate 报告（JSON + HTML）
${SSD}/logs/               # 全平台日志（各服务子目录，见 §14）
```

**跨层通信**：仅 `ck-contracts` 中定义的 path + JSON schema；禁止共享 Python 单例/global。

---

## 6. 包职责与依赖矩阵

| 包 | 职责 | 依赖 |
|----|------|------|
| **ck-contracts** | Path 常量、Snapshot schema、warehouse 列约定 | pydantic, pyyaml |
| **ck-data** | ingest CLI、**入库前 DataCleaner**、warehouse R/W | contracts, pandas, baostock |
| **ck-validate** | run 后审计、数据质量复核、过拟合/未来函数/交易合规 | contracts, pandas, ck-data 读接口 |
| **ck-research** | Lane runner、grid、worker、ResultStore | contracts, pandas, ck-data 读接口 |
| **ck-sim** | score job、sim worker、supervisor | contracts, pandas, ck-data 读接口 |
| **ck-market** | quotes feed | contracts, requests |
| **ck-web** | FastAPI、WS | contracts, fastapi |

**禁止的依赖（CI 检查）**

```
ck-web      → ck-research  ❌
ck-web      → ck-data       ❌
ck-sim      → ck-research  ❌
ck-research → ck-web       ❌
ck-research → ck-sim       ❌
ck-research → ck-validate  ❌   # research 跑完只写 pending；校验由用户/CLI 触发
ck-validate → ck-web       ❌
ck-validate → ck-research  ❌   # 只读 run 产物，不 import grid worker
```

`ck-research` 与 `ck-data`：research 只通过 `ck_data.warehouse.Reader` 读 parquet。  
`ck-validate` 与 `ck-research`：**文件级耦合**（读 runs/、trades、equity）；**零 import 耦合**。

---

## 7. Research Lane 详细设计

### 7.1 Lane 配置示例

```yaml
# config/research/lanes/small_cap/lane.yaml
lane_id: small_cap
strategy_id: small_cap
enabled: true

universe:
  mode: small_cap_bottom
  top_n: 400
  min_avg_amount: 30000000
  rolling_weekly: false

execution:
  top_k: 30
  rebalance_freq: monthly
  initial_capital: 1000000

windows:
  baseline_start: "2020-01-01"
  rolling_days: 500

paths:                          # 可由 defaults 覆盖，显式写出便于审计
  kb: "runtime/research/lanes/small_cap/kb.parquet"
  progress: "runtime/research/lanes/small_cap/progress.json"
  runs_root: "${SSD}/backtest/lanes/small_cap/runs"
```

```yaml
# config/research/lanes/trend/lane.yaml
lane_id: trend
strategy_id: trend
universe:
  mode: liquidity_top
  top_n: 800
  rolling_weekly: true
# ... 独立 grid.yaml / validate.yaml
```

### 7.2 CLI

```bash
# 长跑小市值（Lane 1）
ck-research run --lane small_cap --mode grid_baseline

# 另一终端：趋势实验（Lane 2），不动 small_cap 的 kb/progress
ck-research run --lane trend --mode evolve_once

# 仅 OOS 验证 trend
ck-research oos --lane trend

# run 结束后提醒用户执行（或 Web 一键触发 CLI）
ck-validate audit --lane trend --run-id <run_id>
```

### 7.3 从 Lane 到 Sim 的晋升

```
grid baseline
  → ck-research oos（oos.yaml）
  → ck-validate audit（§15，必须或 warn）
  → run_deep_dive（可选）
  → 人工确认
  → config/sim/accounts/new.yaml
  → ck-sim supervisor 拉起新账户
```

Research **不**自动改 Sim 配置；**audit 未 PASS 的 combo 默认禁止晋升**。

---

## 8. 进程与部署

| 进程 | 命令 | 配置 | 调度 |
|------|------|------|------|
| Web | `ck-web serve` | `config/web/server.yaml`；**单实例**；attach 已有 logd 或按需拉起 | 手动 / 常驻 |
| Logd | `ck-logd serve` | `config/logd/quota.yaml`；**全局单实例**；可独立于 Web 运行 | 手动 / 常驻 |
| Market | `ck-market feed` | `config/market/feed.yaml` | **launchd** 交易日 session（§16.4） |
| Ingest | `ck-data ingest` | `config/data/ingest.yaml` | **launchd/cron** 01:30 + catch-up（§16.3） |
| Backfill | `ck-data backfill` | `config/data/backfill.yaml` + `--source` | 按需 / Agent CLI（§16.6） |
| Score | `ck-sim score --all` | `config/sim/**` | ingest 后脚本 / supervisor chain |
| Sim | `ck-sim run --account X` | `config/sim/accounts/X.yaml` | supervisor 常驻 |
| Research | `ck-research run --lane Y` | `config/research/lanes/Y/**` | 手动 / 长跑 |
| Validate | `ck-validate audit --lane Y --run-id R` | `config/validate/**` + lane `lane.yaml` | run 后 / 手动 |
| Validate（批量） | `ck-validate audit --lane Y --pending` | 消费 `pending_validation.json` | cron 可选 |

Supervisor（可选）：`ck-sim supervisor` 读 `config/sim/accounts/*.yaml`。

---

## 9. 开源依赖（新仓库）

| 依赖 | 包 | 说明 |
|------|-----|------|
| pandas/numpy/pyarrow | 全局 | 数据底座 |
| baostock | ck-data | 日频 |
| requests | ck-market | 腾讯 |
| fastapi/uvicorn | ck-web | UI |
| pydantic/pyyaml/click/loguru | 全局 | 基础设施 |
| lightgbm/pyqlib | ck-research-ml（可选子包） | **Isolate**，默认不装 |
| openai | ck-research | evolve 可选 |

vnpy：**不纳入**新仓库 Phase 1。

---

## 10. 测试与验收（Release 门禁）

### 10.1 Contract 测试（每层 CI 必跑）

- Web 包 import 树不含 `ck_research` / `ck_data.ingest`。
- 各 Layer 启动仅加载允许的配置 glob。
- Snapshot JSON 符合 `ck-contracts` schema。

### 10.2 隔离 acceptance（Release 前必过）

| ID | 场景 | 通过标准 |
|----|------|----------|
| A1 | `ck-research` 故意 SyntaxError | `ck-web serve` 正常启动 |
| A2 | 修改 `lanes/trend/grid.yaml` | `lanes/small_cap/progress.json` mtime/内容不变 |
| A3 | small_cap Lane grid 运行中 | 启动 trend Lane；两 progress 独立递增 |
| A4 | kill research 进程 | Web + Sim 仍正常 |
| A5 | 改 `ck-web` 模板 | research CLI 不受影响 |
| A6 | 改 ingest | research 读 warehouse **向后兼容**（schema test） |
| A7 | 2 sim 账户 + web + market | 文档声明内存下稳定 30min |
| A8 | `ck-validate` SyntaxError | research / web / sim 不受影响 |
| V1 | run 完成未 audit | Web 显示「待校验」；`pending_validation.json` 有条目 |
| V2 | audit 发现涨停买入 | 报告 `FAILED`；combo 不得晋升 sim（门禁） |

### 10.3 Release 流程

1. `develop` 上 acceptance 全绿。  
2. 切 `release/v0.1.0`，仅 doc/fix。  
3. Tag `v0.1.0`，`main` fast-forward 或 merge release。  
4. 运维文档：各进程 launchd 示例。

---

## 11. 自旧项目迁移策略（非运行时耦合）

| 旧模块 | 新归宿 | 方式 |
|--------|--------|------|
| `BacktestRunner` | `ck-research/engine` | 复制改写 + 测试对齐 |
| `factor_hub` | `ck-research/factors` | 按 Lane 注册因子池 |
| `auto_research/worker` | `ck-research/worker` | Lane 上下文注入 |
| `sim_trading/*` | `ck-sim/*` | 多账户重写 |
| `web/server.py` | `ck-web` | **重写**薄 API，不 copy 1700 行 |
| `data/cleaner.py` | `ck-data/cleaner` | 入库六级清洗 |
| `validation/*` | `ck-validate/checks/*` | 回测审计规则 port |
| `validate_positive_combos.py` | `ck-validate/checks/oos.py` | OOS + 滑点 + 涨跌停成交审计 |
**旧 `quant-engine` 不删除**，作为对照与历史 runs 查阅。

---

## 12. 实施阶段（认真做，非快方案）

| 阶段 | 内容 | 产出 |
|------|------|------|
| **S0** | 新 repo、`ck-contracts`（含 logging + `logs_root`）、`ck-logd` 骨架、config 骨架、CI | 可 `ck-logd serve` + 写 SSD 日志 |
| **S1** | `ck-data` ingest + warehouse 读接口 | 日频入仓 |
| **S2** | `ck-research` 单 Lane（trend）+ ResultStore + `pending_validation` | 可 grid + progress |
| **S2b** | `ck-validate` 核心检查 + 报告 + Web 提醒 | audit 报告上 SSD |
| **S3** | 第二 Lane（small_cap）+ 隔离测试 A2/A3 | 多 Lane 并行验证 |
| **S4** | `ck-market` + `ck-sim` 多账户 + score | 模拟盘 |
| **S5** | `ck-web` + `ck-logd` + 日志 API / Dashboard | 替代旧 Web |
| **S6** | acceptance 全绿 → `release/v0.1.0` | 可日常使用 |

预估：**6–10 周**（单人/part-time 可拉长），不以牺牲隔离为代价赶工。

---

## 13. 风险

| 风险 | 缓解 |
|------|------|
| 重写工作量 | 旧代码 port 而非 rewrite 业务算法；Web 重写但 UI 可复用 templates |
| 两 Lane 同时跑 OOM | 默认文档：单 Lane 活跃；supervisor 检测内存拒绝第二 Lane |
| warehouse schema 变更 | contracts 版本号 + migration 脚本 |
| 配置文件过多 | `ck-cli config validate --layer research --lane trend` 统一校验 |
| 仅跑回测未开 logd | 文档要求：长跑 research 前先 `ck-logd serve`；或 ingest 脚本启动前检查 logd |
| Web 单实例误杀 | 启动前检查 `runtime/web/web.lock`；提供 `--force` 仅开发用 |

---

## 14. 日志架构

### 14.1 需求映射

| # | 需求 | 设计 |
|---|------|------|
| 1 | 关键节点实时落盘，事后分析不重开进程 | 各服务写 `${SSD}/logs/{service}/`；Web API tail/download 读 SSD 文件 |
| 2 | 每服务目录 10GB 上限，超阈删最老 1GB | `ck-logd` 周期扫描；按 mtime 删文件直至释放 ≥1GB |
| 3 | 单 log 文件上限 | **500MB** 达阈自动滚动新文件（同进程内 rotation） |
| 4 | 日志存 SSD | `storage.yaml` → `logs_root: ${SSD}/logs`；本机 `runtime/` 不存业务日志 |
| 5 | 可单独跑 logd | `ck-logd serve` 独立 CLI；仅回测时不强制开 Web |
| 6 | Web + logd 单实例 | 各自文件锁；logd 全局唯一；Web 唯一（见 §14.5） |

### 14.2 存储位置与目录布局

**根路径**（`config/storage.yaml`）：

```yaml
ssd_root: "/Volumes/OWC4T/ck-platform-data"
logs_root: "${ssd_root}/logs"    # 与 warehouse、backtest 同级
```

**目录**（均在 SSD，gitignore / 不入库）：

```
${SSD}/logs/
├── web/
├── logd/
├── data/
├── market/
├── validate/
│   └── lanes/
│       ├── small_cap/
│       └── trend/
├── sim/
│   ├── supervisor/
│   └── accounts/
│       ├── trend_main/
│       └── mr_paper/
└── research/
    └── lanes/
        ├── small_cap/
        └── trend/
```

**两级空间控制**

| 级别 | 规则 | 执行者 |
|------|------|--------|
| **单文件** | 当前活跃 log **≥ 500MB** → 关闭并新建 `{ts}_{pid}_part{N}.log` | 各服务 `setup_service_logging()` |
| **服务目录** | 目录总量 **≥ 10GB** → 删最老文件，累计释放 **≥ 1GB** | `ck-logd` 扫描 |

配置（`config/logd/quota.yaml`）：

```yaml
logs_root: "${SSD}/logs"       # 与 storage.yaml 一致，可覆盖
max_file_mb: 500
default_quota_gb: 10
default_reclaim_gb: 1
scan_interval_sec: 60
services:
  - path: web
  - path: data
  - path: market
  - path: validate
  - path: validate/lanes/*
    per_lane: true
  - path: sim
  - path: research/lanes/*
    per_lane: true              # 每个 lane 子目录单独 10GB
```

`ck-contracts` 提供 `resolve_logs_path(service, lane_id=None, account_id=None)`，各进程禁止硬编码路径。

### 14.3 各进程写日志规范

**统一入口**：

```python
from ck_contracts.logging import setup_service_logging

setup_service_logging(
    service="research",
    lane_id="small_cap",
    level="INFO",
    max_file_mb=500,              # 默认 500，来自 quota.yaml
)
```

**文件命名**：`${SSD}/logs/{service}/.../{YYYY-MM-DD_HH-mm-ss}_{pid}.log`（滚动后 `_part2`、`_part3`…）  
**实时性**：`enqueue=True` + INFO 及以上 flush（或 line-buffered）。

**必须打日志的关键节点**：

| 服务 | 关键节点 |
|------|----------|
| web | 启动/锁、logd attach 或 spawn、API 错误、shutdown |
| logd | 扫描起止、目录超阈、删除清单、单文件超 500MB 告警（只读观测） |
| data | ingest 起止、symbol 数、失败重试 |
| market | feed 周期、quotes 写入、API 失败 |
| sim | 账户 cycle、买卖、score 加载 |
| research | lane 启动、combo 起止、worker 结果、progress、OOM |
| validate | audit 起止、各检查项 PASS/FAIL、报告路径 |

### 14.4 logd 运行模式（独立 + Web attach）

**模式 A — 独立运行（仅回测 / 无 UI）**

```bash
ck-logd serve --config config/logd/quota.yaml
# 持有 runtime/logd/logd.lock，写 runtime/logd/logd.pid
# owner: standalone
```

**模式 B — Web 启动时**

```
ck-web serve
  ├─ acquire runtime/web/web.lock
  ├─ if logd 已在运行（logd.pid 有效）:
  │     attach only（logd_owned=false）
  └─ else:
        spawn ck-logd serve（logd_owned=true）
  ├─ FastAPI 服务
  └─ shutdown:
        if logd_owned: SIGTERM logd 并 wait
        if attach only: **不**停止 logd
        release web.lock
```

**pid / 元数据**（`runtime/logd/logd.meta.json`）：

```json
{
  "pid": 12345,
  "owner": "standalone | web",
  "web_pid": null,
  "started_at": "2026-06-13T10:00:00+08:00"
}
```

**典型场景**

| 场景 | 命令 |
|------|------|
| 只跑回测 | `ck-logd serve` → `ck-research run --lane trend` |
| 控制台 + 模拟盘 | `ck-web serve`（无 logd 则自动拉起） |
| 回测已跑 logd，再开 Web | Web attach，关 Web **不**杀 logd |
| Web 先开（owned logd），关 Web | logd 一并退出；长跑任务前改 **先独立 logd** |

**第二 logd 实例**：检测 `logd.lock` 已占用 → 拒绝启动并打印已有 pid。

### 14.5 单实例规则

| 组件 | 单实例 | 说明 |
|------|--------|------|
| **ck-logd** | ✅ 全局唯一 | 一个 lock 管 `${SSD}/logs` 配额；Web 与 CLI 共用同一 daemon |
| **ck-web** | ✅ 全局唯一 | 端口 / WS / UI 状态 |

**不强制单实例**：research lane、sim 账户、ingest 单次任务。

### 14.6 Web 日志 API（读 SSD 文件）

| 端点 | 作用 |
|------|------|
| `GET /api/logs/services` | 服务列表、目录大小、是否超阈、logd owner/状态 |
| `GET /api/logs/{service}/files` | 文件列表；`lane` / `account` query |
| `GET /api/logs/{service}/tail` | tail / offset |
| `GET /api/logs/{service}/download` | 下载单个 log |

Web 未运行时：直接用 `tail -f ${SSD}/logs/research/lanes/trend/...` 或事后打开 Web 查历史。

### 14.7 与层间隔离的关系

- logd 不 import research/sim；只扫描 `${SSD}/logs/**`。
- 日志与 warehouse 同在 SSD，**本机拔盘**时：warehouse 只读失败 + 日志无法写入 → `storage.yaml` 与挂载检测同 tiered-storage 设计。
- Web attach logd 仍为控制面能力，**不**引入回测业务耦合。

### 14.8 验收（日志）

| ID | 场景 | 通过标准 |
|----|------|----------|
| L1 | research 跑 grid | `${SSD}/logs/research/lanes/trend/*.log` 实时增长 |
| L2 | 单文件写满 500MB | 自动出现 `_part2` 新文件，进程不中断 |
| L3 | 目录人为塞至 10GB+ | 60s 内 logd 删最老文件，释放 ≥1GB |
| L4 | 仅 `ck-logd serve` + research | 无 Web，配额与 rotation 仍生效 |
| L5 | logd standalone → 再开 Web → 关 Web | logd **仍在** |
| L6 | Web owned logd → 关 Web | logd 退出 |
| L7 | 启动第二个 ck-logd / ck-web | 第二实例拒绝 |
| L8 | Web tail API | 不重启 research 可查看最新 500 行 |

---

## 15. 数据清洗与回测校验（`ck-validate`）

### 15.1 职责划分：三层校验（Defense in Depth）

**原则**：`ck-validate` 是**事后审计**，**不能替代**各服务在自身代码路径里的运行时判断。  
否则会出现「回测/模拟照样脏跑，指望 audit 兜底」—— audit 只能发现，**不能阻止**错误成交。

```
┌─────────────────────────────────────────────────────────────┐
│ L3  ck-validate（事后）  交叉复核、过拟合统计、晋升门禁      │
├─────────────────────────────────────────────────────────────┤
│ L2  ck-research / ck-sim（运行时）  下单前硬规则、NaN 剔除   │
├─────────────────────────────────────────────────────────────┤
│ L1  ck-data（入库）  清洗、打标、corrupt 行、质量分           │
└─────────────────────────────────────────────────────────────┘
         数据越往下游，越应「已标坑 + 已过滤 + 已可成交」
```

| 层级 | 包 | 时机 | 作用 |
|------|-----|------|------|
| **L1 入库** | `ck-data` | ingest 写 warehouse 前 | 复权、停牌、涨跌停、ST 标记、异常值、NaN→corrupt |
| **L2 运行时** | `ck-research`、`ck-sim` | 算因子、排序、**下单前** | **必须**执行与实盘一致的 hard guard（见 §15.9） |
| **L3 事后** | `ck-validate` | run 结束后 | 审计 L1/L2 是否漏网 + 过拟合/统计检验 + 晋升门禁 |

L3 发现 L2 违规 → 说明**引擎 bug**，修引擎而非只改 audit。  
L3 PASS 但 L2 无 guard → 设计不合格（禁止上线）。

### 15.1b 清洗 vs 校验（L1 vs L3）

| | L1 清洗 | L3 audit |
|--|---------|----------|
| 改数据吗 | 打标、算 `_limit_status`，corrupt 行保留但标记 | **只读**，不改 run |
| 阻止交易吗 | 否（标记供下游用） | 否（事后报告） |
| 谁阻止交易 | **L2 引擎**读标记后拒绝下单 | — |

### 15.2 回测结束 → 提醒校验

`ck-research` 在 run 完成时：

1. 写 `manifest.json`，字段 `validation_status: pending`。
2. 追加 `runtime/research/lanes/{lane}/pending_validation.json`：

```json
{
  "runs": [
    {
      "run_id": "20260613_trend_grid_001",
      "finished_at": "2026-06-13T08:00:00+08:00",
      "n_combos": 120,
      "status": "pending"
    }
  ]
}
```

3. 日志 WARN：`Run {run_id} 待校验 → ck-validate audit --lane {lane} --run-id {run_id}`。

**Web**（只读）：

- Research 页 / Run 卡片：**黄色「待校验」** 徽章。
- `GET /api/research/lanes/{lane}/pending-validation`。
- `POST /api/research/lanes/{lane}/runs/{run_id}/audit` → **子进程调用** `ck-validate`（Web 不 import 校验逻辑）。

用户也可 CLI 手动执行；**不强制自动 audit**（避免长跑 grid 后立即双倍算力），但 **晋升 sim 前强制 PASS**。

### 15.3 校验项（检查清单）

每个 combo（或 top-N combo）生成 **`AuditReport`**，写入：

```
${SSD}/audit/lanes/{lane_id}/runs/{run_id}/{combo_id}.json
${SSD}/audit/lanes/{lane_id}/runs/{run_id}/summary.html
```

| 类别 | 检查 ID | 内容 | 失败含义 |
|------|---------|------|----------|
| **交易合规** | `T1` | 涨停日买入、跌停日卖出 | 回测引擎未正确执行 A 股规则 |
| | `T2` | 停牌日成交 | 流动性/状态机错误 |
| | `T3` | T+1 违规（卖昨日未持仓） | 持仓/accounting bug |
| | `T4` | 成交价偏离（无 bid/ask 时用 close 但未加滑点） | 过于乐观 |
| **数据 / NaN** | `D1` | 因子矩阵 NaN 率 > 阈值；信号日 NaN 仍参与排序 | 脏数据污染 combo |
| | `D2` | 前向填充（ffill）跨越多日缺失 | 隐含未来信息 |
| | `D3` | 回测窗口内 warehouse 缺 bar 比例 | 样本不完整 |
| | `D4` | `_quality_score` 过低仍入选 top_k | 低质量 bar 参与 |
| **ST / 特殊标的** | `S1` | lane 配置 `exclude_st: true` 时仍交易 ST/*ST | 过滤未生效 |
| | `S2` | 退市整理期标的成交 | 极端风险未排除 |
| **未来函数** | `L1` | Lag-1：信号延迟 1 日，Sharpe 崩塌 (>50% drop) | 疑似 lookahead |
| | `L2` | 因子定义静态审计（registry metadata：`uses_future_data`） | 公式含未来字段 |
| | `L3` | 滚动 universe 是否用了 as-of 之后才知道的成份 | 幸存者/成份前瞻 |
| **过拟合** | `O1` | IS vs OOS Sharpe（`oos.yaml` 窗口） | 样本内虚高 |
| | `O2` | Rolling OOS 窗口 IC 正比率 | 只在个别时段有效 |
| | `O3` | 按年 Sharpe：OOS 年多数为负 | 单年运气 |
| | `O4` | 滑点压力（30/50bp）OOS 仍为正 | 成本敏感 |
| | `O5` | 参数敏感性：±1 因子替换 Sharpe 波动 | 脆弱 combo |

**主流方案补充（L3，Phase 2+）** — 见 §15.10

| 类别 | 检查 ID | 内容 |
|------|---------|------|
| **多重检验** | `O6` | Deflated Sharpe / MinTRL（grid 试 N 个 combo 后 Sharpe  deflate） |
| | `O7` | 组合搜索数量记录；p-value 校正（Bonferroni 或 BH-FDR） |
| **样本纯度** | `O8` | Purged K-Fold / embargo（若用 ML 标签） |
| **容量** | `C1` | 日均成交额参与率 > X% 时标记不可实盘 |
| | `C2` | 换手 vs ADV；top_k 加权冲击粗算 |
| **风格暴露** | `R1` | 收益对规模/行业/β 回归残差；是否只是买 beta |
| | `R2` | 行业集中度 vs lane 限制 |
| **数据 PIT** | `P1` | 基本面因子（PE 等）as-of 日 ≤ 信号日 |
| | `P2` | 幸存者偏差：universe 是否含已退市股历史 |
| **执行一致性** | `E1` | 同一 combo 在 research vs sim **成交规则 hash** 一致 |
| | `E2` | 回测 vs 纸交易 reconciliation 样本期误差界 |

**汇总判定**

```yaml
# config/validate/defaults.yaml
gate_mode: strict          # strict | warn
promotion_requires: pass   # sim 晋升门禁
fail_on: [T1, T2, L1, D1, S1]   # 任一 FAIL → 整体 FAIL
warn_on: [O2, O3]
```

### 15.4 为什么要剔除 ST（`*ST` / `ST`）

| 原因 | 说明 |
|------|------|
| **涨跌幅规则不同** | ST 一般 ±5%，主板 ±10%；回测若统一规则会**错算可成交性** |
| **退市与极端风险** | 财务恶化、退市整理；收益分布 fat tail，Sharpe **严重误导** |
| **流动性差** | 成交额低，滑点与「能否买到」与模型假设不符 |
| **策略语义** | 趋势/小市值等因子多针对「正常定价」股票；ST 是事件驱动，**不应与因子 alpha 混为一谈** |
| **监管标识** | ST 表示风险警示；实盘很多账户**策略性不碰** |

默认：`lane.yaml` 中 `universe.exclude_st: true`；`ck-data` cleaner 打 `_is_st` 标记；`ck-validate` 审计 trades 是否违规含 ST。

### 15.5 NaN 处理原则

| 环节 | 规则 |
|------|------|
| **ck-data 入库** | 必要字段 NaN → 该行 `_is_corrupt`；不参与 factor 默认池 |
| **ck-research 算因子** | 信号日 NaN → **不参与** 当日截面排序（非填 0 非 ffill） |
| **ck-validate 审计** | 统计「NaN 信号仍成交」笔数；>0 则 `D1` FAIL |

完整与主流差距及实现次序见 **§17**。

### 15.9 各服务运行时校验（L2，必须在自身代码内）

与 `ck-validate` **重复故意为之**：L2 阻止错误；L3 证明 L2 生效并抓漏网。

#### ck-data（入库）

| Guard | 行为 |
|-------|------|
| 必要 OHLCV NaN | `_is_corrupt=True`，写 alert |
| 停牌 | `_limit_status=suspended` |
| 涨跌停 | `_limit_status=limit_up/down`（按 board/ST 规则） |
| ST/*ST | `_is_st=True`（名称 + 代码段规则） |
| 复权因子缺失 | 告警；默认 1.0 并标记 suspicious |
| 入库后 | 写 `ingest/quality_report.json`（symbol 数、corrupt 率） |

#### ck-research / 回测引擎（与 ck-sim **共用** `ck-contracts.execution`）

| Guard | 下单前 | 说明 |
|-------|--------|------|
| 涨停 | **拒绝买入** | 读 `_limit_status` |
| 跌停 | **拒绝卖出**（除强制平仓策略） | |
| 停牌 | **拒绝买卖** | |
| ST | universe `exclude_st` 时 **不入池、不排序** | |
| NaN 信号 | **不参与** top_k 排序 | |
| corrupt bar | 跳过该 symbol 该日 | |
| T+1 | 当日买入不可卖 | |
| 100 股整数 | 向下取整；不足 1 手不买 | |
| 滑点/佣金 | 每笔强制扣减 | 与 sim 同一函数 |
| 最低佣金 | 5 元等可配置 | |

**关键**：`execute_trade()` / `is_tradable()` 放在 **`ck-contracts` 或 `ck-core-execution`**，research 与 sim **同一实现**；validate 的 `E1` 检查 hash 一致。

#### ck-sim（模拟盘）

| Guard | 行为 |
|-------|------|
| 同上 execution 模块 | 与回测一致 |
| 盘中无报价 | 跳过或沿用规则文档化 |
| 卖一/买一 | 模拟成交价（已有设计） |
| 下单前 | 再次读 ST/停牌（实时 detail 若可用） |

#### ck-score（打分）

| Guard | 行为 |
|-------|------|
| 因子 NaN | 不写 score 或 score=null，sim 不买入 |
| universe | 与 lane/account 配置一致 |

**测试要求**：每层 Guard 有 **单元测试**；L3 audit 有 **集成测试**；`E1` 保证 research/sim 同源。

### 15.10 与主流方案对照 — 够不够？还缺什么？

#### 已覆盖（A 股因子网格场景）

- 交易微观结构（涨跌停、停牌、T+1、手数）
- ST / 数据 NaN / 质量分
- Lag-1、rolling OOS、IS/OOS、滑点压力
- 滚动 universe 前瞻（L3）
- 三层 defense in depth（§15.9）

#### 主流机构 / 平台常见、我们 Phase 1 可简化的

| 主流项 | 代表 | 建议阶段 |
|--------|------|----------|
| **Deflated Sharpe Ratio** | Bailey & López de Prado | S2b+ `O6`；grid 必开 |
| **Combinatorial Purged CV** | 同作者 | 上 ML/标签预测时 `O8` |
| **White's Reality Check / SPA** | 多重策略比较 | 多 Lane 很多 combo 时 optional |
| **Point-in-Time 基本面** | WorldQuant / 买方 PIT DB | 用 PE/PB 因子时 `P1` 必做 |
| **幸存者偏差免费 universe** | CRSP / 万得 PIT 成份 | `P2`；rolling universe 已部分覆盖 |
| **Capacity / market impact** | Almgren-Chriss 简化 | `C1/C2`；小市值 lane 必看 |
| **Regime conditioning** | 牛熊分档 IC | 已有 `O2/O3` 雏形；可加 breadth |
| | RS1/RS2 regime stability | 2026-06-15 — `regime_ic` artifact + WARN gates (FRS spec) |
| **Backtest vs live reconciliation** | 所有实盘团队 | `E2`；sim 上线后每周跑 |
| **Same code path** | QuantConnect 等 | **`E1` 强制**；execution 共享模块 |
| **Factor decay monitor** | live IC 跟踪 | sim 层 weekly，非 validate 一次性 |

**结论**：§15.3 对 **「数据有没有骗人、引擎有没有 bug」** 够用了；对 **「grid 搜出来的 Sharpe 是不是假阳性」** 必须补 `O6/O7` — **O6 已提升至 §17 Wave 1（S2b 强制）**，与 Qlib / 买方 workflow 对齐。

#### 实施优先级（与 §17 路线图对齐）

| 优先级 | 内容 | §17 ID |
|--------|------|--------|
| **P0** | L2 execution 共享 + T1/ST/NaN guards + 单测 | R-07 |
| **P0** | L3 T/D/S/L/O1–O5 + 晋升门禁 | — |
| **P0** | Run 可复现 bundle + warehouse manifest | R-01, R-02 |
| **P0** | O6 Deflated Sharpe（grid lane **强制**） | R-05 |
| **P1** | E1 research/sim execution parity | R-07, §16.10 |
| **P1** | Instrument master + trading calendar | R-03 |
| **P2** | C1/C2 容量、P1 PIT、R1/R2 风格、E2 reconciliation | R-12–R-18 |

### 15.6 CLI 与配置

```bash
# 校验单次 run
ck-validate audit --lane trend --run-id 20260613_trend_grid_001

# 消费 pending 队列
ck-validate audit --lane trend --pending

# 仅校验单个 combo
ck-validate audit --lane trend --run-id R --combo-id C

# 数据质量 spot-check（不入库前，对 parquet 抽样）
ck-validate data-check --symbols 000001.SZ,600000.SH --start 2024-01-01
```

`config/validate/checks.yaml`：各检查阈值（NaN 率 5%、lag1 drop 50% 等）。

### 15.7 隔离与依赖

- `ck-validate` **只读**：warehouse、run manifest、trades、equity、factor 缓存快照。
- **只写**：`${SSD}/audit/`、`pending_validation` 状态更新（`validated` / `failed`）。
- **不** import `ck-research` worker；**不**改 KB / progress / sim。
- 改校验规则 **不影响** Web 启动、sim 打分、ingest（独立包 + 独立配置）。

日志：`${SSD}/logs/validate/lanes/{lane_id}/`（受 logd 10GB 配额管理）。

### 15.8 验收（校验）

| ID | 场景 | 通过标准 |
|----|------|----------|
| VA1 | 故意涨停买入 run | `T1` FAIL，summary 红色 |
| VA2 | NaN 信号成交 | `D1` FAIL |
| VA3 | ST 过滤开启仍买 ST | `S1` FAIL |
| VA4 | Lag-1 Sharpe 跌 60% | `L1` FAIL |
| VA5 | run 完成 | Web 显示待校验；audit 后徽章变 PASS/FAIL |
| VA6 | validate 包 SyntaxError | research / web 仍可运行 |
| VA7 | audit PASS combo | 允许写入 sim 晋升候选；FAIL 拒绝 |
| VA8 | research 故意关闭 ST guard | L2 单测 FAIL；L3 `S1` FAIL |
| VA9 | research vs sim 同笔信号 | `E1` execution hash 一致 |

---

## 16. 网络层与数据服务（ingest / market / backfill）

> 回应：① 夜间 Baostock 定时但机器/服务未必在跑；② 实盘行情是否必须依赖 Web；③ 回测所需数据是否每日齐全；④ 历史补数与新 API（Tushare Pro / Wind）如何迭代接入。

### 16.1 设计原则（与旧系统对比）

| 旧 `quant-engine` 反模式 | ck-platform 目标 |
|--------------------------|------------------|
| `daily_data_refresh()` 在 Web `lifespan` 里 `asyncio.create_task`，**Web 不跑 = 不入仓** | 日频入库由 **`ck-data ingest` + launchd/cron** 驱动，与 Web **零生命周期绑定** |
| 因子矩阵、评分与 ingest 混在同一 nightly 任务 | **ingest 只写 warehouse**；因子/评分由 research lane 或 `ck-sim score` **各自调度** |
| 腾讯行情逻辑散落在 Web / sim 内 | **`ck-market feed` 独立进程**，Sim/Web **只读** `runtime/market/quotes.json` |
| 新数据源改 `factory.py` + 全局 `settings.yaml` | **插件式 `DataSource`**：新增 `sources/*.py` + 注册 + 域配置，**不改其他层** |

**依赖方向（不变）**：`ck-web` ❌ import `ck-data.ingest` / `ck-market` 实现；Web 仅读 warehouse 元数据与 quotes 快照做展示。

### 16.2 三类数据任务（进程边界）

```
┌─────────────────────────────────────────────────────────────────┐
│  OS 调度层（launchd / cron，不依赖任何 Python 服务常驻）           │
├─────────────────────────────────────────────────────────────────┤
│  A. 日频入库     ck-data ingest          默认 01:30（可配置）      │
│  B. 盘中行情     ck-market feed          交易日 09:15–15:05       │
│  C. 按需补数     ck-data backfill        人工 / Agent / CI 触发   │
└─────────────────────────────────────────────────────────────────┘
         │                    │                      │
         ▼                    ▼                      ▼
   ${SSD}/warehouse/    runtime/market/      warehouse 分区增量
   ingest/quality_*     quotes.json           backfill/manifest.json
```

| 任务 | 命令 | 谁消费 | Web 是否必须运行 |
|------|------|--------|------------------|
| **A 日频** | `ck-data ingest --mode incremental` | research / sim / validate 读 warehouse | **否** |
| **B 盘中** | `ck-market feed --config config/market/feed.yaml` | `ck-sim run` 读 quotes；Web 展示 | **否**（Sim 依赖 **market feed**，不依赖 Web） |
| **C 补数** | `ck-data backfill --source X --start … --end …` | 同上 | **否** |

**Sim 实盘链路**：`launchd` 在交易日拉起 `ck-market feed` + `ck-sim supervisor`；Web 仅为 UI，关掉 Web **不影响** sim 打分与下单模拟。

### 16.3 问题 1：晚上固定时间更新，但服务不一定在跑

**结论**：不依赖「晚上有服务在跑」，依赖 **OS 级定时 + 短生命周期 CLI**。

1. **调度载体**：macOS 推荐 `~/Library/LaunchAgents/com.ckplatform.ingest.plist`（或仓库内 `deploy/launchd/` 模板 + 文档安装）；Linux 用 cron。  
   - `ProgramArguments`: `ck-data ingest --config config/data/ingest.yaml`  
   - `StartCalendarInterval`: 每天 **01:30**（避开旧系统 01:00，可配置）  
   - `StandardOutPath` / `StandardErrorPath` → `${SSD}/logs/data/ingest/`（经 logd 或 ingest 自带 file handler）

2. **机器关机错过任务**：ingest 启动时读 `runtime/ingest/last_refresh.json`：  
   - 若 `last_success_date < 最近已收盘交易日`，自动跑 **incremental catch-up**（非全量）。  
   - 可选 `ck-data ingest --catch-up-only` 供登录时手动补跑。

3. **与 logd 关系**：ingest **不 require** logd 常驻；若 `CK_LOGD_URL` 可达则走集中日志，否则写 `${SSD}/logs/data/` 本地文件（与 §14 一致）。

4. **禁止**：在 `ck-web serve` 内嵌 `while True: wait_until(1,0)` 类逻辑（旧 `server.py:255` 为 **port 时删除** 的参考）。

### 16.4 问题 2：实盘定时拉腾讯 API — 是否依托 Web？

**结论：否。** 盘中行情由 **`ck-market` 独立进程** 负责；Web 只是读者之一。

| 组件 | 职责 |
|------|------|
| `ck-market feed` | 按 `feed.yaml` 的 `interval_sec`（如 3s）拉腾讯（或可切换 provider），原子写 `runtime/market/quotes.json` |
| `ck-sim run` | 读 quotes + warehouse 日频，执行 score / 模拟成交 |
| `ck-web` | HTTP 读 quotes 展示；**不**发起行情 HTTP |

**launchd 示例（交易日）**：

- `com.ckplatform.market.plist`：`StartCalendarInterval` 周一–五 09:14；`KeepAlive` 仅在 `feed.yaml` 声明的 session 窗口内由 wrapper 脚本控制退出（15:05 后进程结束，释放内存）。

**provider 插件**：与 §16.6 同源，`ck_market.providers.tencent.TencentProvider`；未来 `sina` / 券商 API 新增文件即可，**不**改 Web。

### 16.5 问题 3：每天回测需要的数据，是否都会更新？

**结论：分域更新；ingest 只保证「日频 OHLCV + 入库清洗字段」每日增量；其余由显式任务或 lane 配置负责。**

#### 16.5.1 数据域与更新频率

| 数据域 | 存储 | 默认更新方式 | 回测是否必需 |  stale 行为 |
|--------|------|--------------|--------------|-------------|
| 日频 OHLCV + adj | `${SSD}/warehouse/daily/` | **A**  nightly ingest | ✅ 必需 | research **preflight** FAIL |
| 涨跌停 / ST / 停牌标记 | warehouse 列 + `_limit_status` | **A** cleaner 入库时 | ✅ 必需 | L1 quality + L3 |
| 复权因子 | `warehouse/adj/` 或 daily 列 | **A**；缺失时 ingest 可选 `--with-adj` | ✅ 必需 | preflight WARN/FAIL |
| 基本面 / 估值 | `warehouse/fundamental/` | **C** backfill 或周调度 `ingest --domains fundamental` | 视 lane 因子 | lane.yaml `required_domains` |
| 分钟线 | `warehouse/minute/` | **C** 按需 backfill，**不** nightly 全量 | 仅分钟策略 lane | lane 声明 |
| 因子矩阵缓存 | `${SSD}/backtest/lanes/{id}/factors/` 或 warehouse 快照 | **lane job** / `ck-research materialize` | 视 pipeline | 可 `--refresh-factors` |
| Universe 快照 | `runtime/research/lanes/{id}/universe/` | lane 配置：rolling weekly 或 ingest 后 as-of | ✅ 必需 | universe 版本 pinned |
| 盘中价 | `runtime/market/quotes.json` | **B** market feed | sim 必需；**纯日频回测不需要** | sim 暂停下单 |

#### 16.5.2 Research 启动前检查（preflight）

`ck-research run --lane X` 在 worker 启动前执行 **只读** preflight（实现于 `ck-research`，读 `ck-data` Reader + `runtime/ingest/last_refresh.json`）：

```yaml
# config/research/lanes/small_cap/lane.yaml（片段）
data:
  required_domains: [daily]
  max_stale_days: 1          # 相对最近已收盘交易日
  optional_domains: [fundamental]
```

- `max_stale_days` 超限 → **拒绝启动**，日志明确「请先 `ck-data ingest` 或 `--catch-up-only`」。  
- 不静默使用过期 warehouse（旧系统 ingest 失败仅 warning 的问题在此 **fail-fast**）。

#### 16.5.3 nightly ingest 默认 scope（`config/data/ingest.yaml`）

```yaml
mode: incremental          # incremental | full（仅灾难恢复）
domains:
  - daily                  # Phase 1 默认只开 daily
schedule:
  calendar_time: "01:30"
  catch_up_on_start: true
universe:
  source: baostock_all_a   # 或 watchlist 文件
post_ingest:
  write_quality_report: true
  # 不在此跑 factor / sim score
```

因子与 sim 评分：**独立 launchd 或 sim supervisor 内 chain**（例如 ingest 成功后再 `ck-sim score --all`，通过 **shell 脚本或 launchd `StartOnSuccess`**，而非 Python import 链）。

### 16.6 问题 4：历史补数、新 API 接入 — 代码迭代

**结论**：`ck-data` 提供 **可注册 DataSource 插件 + CLI**；Agent 通过 **documented CLI / Cursor Skill** 触发，无需改 Web。

#### 16.6.1 DataSource 插件契约

```python
# packages/ck-data/src/ck_data/sources/base.py（概念）
class DataSource(Protocol):
    name: str
    def fetch_daily(self, symbols, start, end, fields) -> pd.DataFrame: ...
    def fetch_minute(self, symbols, start, end, freq) -> pd.DataFrame: ...
    def fetch_fundamentals(self, symbols, start, end, fields) -> pd.DataFrame: ...
```

**新增付费源（Tushare Pro / Wind）步骤**（仅改 `ck-data` + 配置 + 测试）：

1. 新增 `ck_data/sources/tushare_pro.py`（或 `wind.py`），实现 `DataSource`。  
2. 在 `ck_data/sources/registry.py` 注册：`REGISTRY["tushare_pro"] = TushareProSource`。  
3. 新增 `config/data/sources/tushare_pro.yaml`（token 走 **环境变量** `TUSHARE_TOKEN`，不进 Git）。  
4. 在 `config/data/ingest.yaml` 的 `domains.daily.primary_source` 或 backfill 时 `--source tushare_pro` 选用。  
5. 契约测试：`tests/test_sources_tushare_pro.py` mock HTTP，不依赖真实 token。

**多源合并策略**（Phase 1 简单规则）：

- 每个 domain 配置 **单一 primary** + 可选 **fallback** 列表。  
- 同 symbol-date **不自动混源**；切换 primary 需 `backfill --replace-domain daily --source new` 显式声明。  
- Wind 等商业源：通常只接 **fundamental / index**，daily 仍 Baostock，通过 `domains.fundamental.primary_source: wind` 隔离。

#### 16.6.2 CLI 面（ck-data 包）

| 命令 | 用途 |
|------|------|
| `ck-data ingest` | 默认 incremental nightly / catch-up |
| `ck-data ingest --mode full --yes` | 灾难重建（需确认 flag） |
| `ck-data backfill --source baostock --domain daily --start 2020-01-01 --end 2024-12-31` | 历史补数 |
| `ck-data backfill --symbols-file watchlist.txt --domain minute --freq 5m` | 分钟域补数 |
| `ck-data source list` | 打印 registry 与各 source 支持的 domains |
| `ck-data source doctor --source tushare_pro` | 测连通性 / token / 配额 |
| `ck-data status` | 打印 last_refresh、warehouse 各 domain 行数、最新交易日 |

写入 `${SSD}/warehouse/` 前 **一律经 DataCleaner（L1）**；backfill 与 ingest 共用 `Writer`，避免双路径。

#### 16.6.3 Agent / Skill 边界

仓库提供 `docs/operations/data-backfill.md` + 可选 Cursor Skill **`ck-data-backfill`**（仅包装上述 CLI，不新增 HTTP API Phase 1）：

- Skill 输入：domain、date range、source 名、symbols。  
- Skill 输出：执行的 CLI、manifest 路径、`quality_report` 摘要。  
- **不提供** Web 上「一键全量 backfill」按钮（避免误触与长任务占 Web worker）；Web 可只读展示 `ck-data status` 缓存。

Phase 2+ 若需要 HTTP：独立 **`ck-data serve --readonly`** 只暴露 status，**写操作仍 CLI**（防止未授权全量拉数）。

### 16.7 配置增补（config/data/）

```
config/data/
├── ingest.yaml              # 调度默认、domains、universe
├── sources/
│   ├── baostock.yaml
│   ├── tushare_pro.yaml     # token: ${TUSHARE_TOKEN}
│   └── wind.yaml            # 预留
└── backfill.yaml            # 默认 batch_size、retry、rate_limit
```

`config/market/feed.yaml`：

```yaml
provider: tencent
interval_sec: 3
session:
  start: "09:15"
  end: "15:05"
  timezone: Asia/Shanghai
output: runtime/market/quotes.json
```

### 16.8 验收（数据层）

| ID | 场景 | 通过标准 |
|----|------|----------|
| DA1 | Web 未启动，launchd 触发 ingest | warehouse 更新，`last_refresh.json` 日期为最近交易日 |
| DA2 | 01:30 机器关机，次日开机 | `catch_up_on_start` 补跑 incremental，无重复全量 |
| DA3 | Web 未启动，market feed + sim | sim 能读 quotes 并 score |
| DA4 | research preflight | warehouse  stale > `max_stale_days` 时拒绝启动并提示 CLI |
| DA5 | 新增 mock source 注册 | 不修改 ck-web / ck-research import 树即可 `backfill --source mock` |
| DA6 | ingest 失败 | quality_report 记录失败域；**不**写 last_success_date |
| DA7 | 切换 tushare primary | 仅 `ck-data` 包变更 + 配置；contract test 通过 |

### 16.9 双时间线：warehouse（T+1）vs quotes（盘中）

Baostock 日 K **收盘后次日**才进 warehouse；腾讯 quotes **盘中实时**。二者不可合并为「每晚一条 ingest 就够用」。

#### 16.9.1 时间轴（示例：周三）

| 时刻 | `${SSD}/warehouse/daily/` | `runtime/market/quotes.json` |
|------|---------------------------|------------------------------|
| 周三 10:00 盘中 | 最新正式 bar ≈ **周二收盘** | **周三实时**价、五档 |
| 周三 15:00 收盘 | 通常仍 **无周三**正式 bar | 周三收盘价（实时，非入库） |
| 周四 01:30 ingest | **周三**正式日 K 入仓 | — |

#### 16.9.2 各层读哪条线

| 消费者 | 主数据 | 盘中补充 |
|--------|--------|----------|
| `ck-research` 回测 | warehouse only | ❌ 不用 quotes |
| `ck-validate` L3 | warehouse + run 产物 | ❌ |
| `ck-sim score` | warehouse 历史 | 可选：用 quotes **内存 patch 今日 K**（见 16.9.3） |
| `ck-sim run` 成交 | quotes（买一/卖一） | warehouse 不参与定价 |

**禁止**：把腾讯 tick 直接 append 进 `warehouse/daily/` 作为正式 bar（污染回测可复现性）。  
**允许**：score 阶段 in-memory patch；Phase 2+ 可写 `warehouse/daily/provisional/` 供 sim 只读，次日 ingest **覆盖**为正式 bar。

#### 16.9.3 盘中因子分 patch（port `_patch_intraday_bars`）

`ck-sim score` 流程：

1. 从 warehouse 加载 lookback（至 **上一正式交易日**）。  
2. 若 `quotes.json` 存在且 session 内：对 universe 内 symbol **追加/覆盖今日 OHLCV（内存）**。  
3. 算 composite signal → 写 `runtime/sim/{account}/scores.parquet`（或 `runtime/scores/`）。  
4. **不写回** warehouse parquet。

`ck-sim run` 读 scores + quotes；成交价 **仅**来自 quotes 的 `ask1`/`bid1`。

### 16.10 Sim 精度预期与已知偏差

> Sim **不是**券商级成交仿真器；用途是验证 **信号 + L2 风控 + 能否成交**，再决定是否小仓实盘。  
> 回测看 **长期收益**；sim 看 **规则与可执行性**；真钱前仍需券商 paper / 小仓。

#### 16.10.1 Sim 定位（能信什么、不能信什么）

| 目标 | Sim 是否合适 | 说明 |
|------|-------------|------|
| 涨跌停/T+1/ST 会不会拦单 | ✅ 适合 | L2 + quotes 五档 |
| 策略逻辑会不会频繁误触发 | ✅ 适合 | 多账户长跑 |
| 回测年化能否 1:1 外推 | ❌ 不适合 | 信号时点 + 数据源不同 |
| 大单冲击、排队成交 | ❌ Phase 1 不做 | 见 16.10.4 |
| 精确到分的 PnL vs 券商对账单 | ❌ 不适合 | 无通道级仿真 |

#### 16.10.2 腾讯 quotes 成交：合理之处

| 机制 | 实现 | 相对「用收盘价」 |
|------|------|------------------|
| 买入价 | `ask1`（卖一） | 更偏贵，更接近主动买 |
| 卖出价 | `bid1`（买一） | 更偏便宜，更接近主动卖 |
| 涨停买不到 | `ask1 <= 0` | ✅ |
| 跌停卖不出 | `bid1 <= 0` | ✅ |
| A 股手数 | 100 股整数倍 | ✅ |
| 延迟 | feed 间隔 ~3s（可配置） | 价已变仍可能成交在旧价 |

#### 16.10.3 已知偏差表（Research / Sim / 实盘）

| # | 偏差 | Research（回测） | Sim（模拟盘） | 实盘 | Phase 1 处理 |
|---|------|------------------|---------------|------|--------------|
| R1 | **信号时点** | 按 warehouse 日 K 对齐（通常 T 日收盘信号 → T+1 执行） | 盘中 score + 盘中下单 | 人工/算法下单时刻 | 文档声明；lane 配置 `signal_timing` |
| R2 | **成交价** | 收盘 / bar 价 + `execute_trade()` 滑点 | 腾讯 `ask1`/`bid1` | 券商回报 | **E1** 共用 `ck_contracts.execution`（规则 hash 一致；价源可不同） |
| R3 | **佣金/印花税** | `commission_rate` + `slippage_rate` | **必须**与回测同一函数扣减 | 券商费率 | **P0**；旧 `sim_account` 未扣为已知 bug，ck-sim **禁止** |
| R4 | **数据时效** | 全 history warehouse | warehouse 至昨日 + quotes 今日 | 实时 | §16.9 patch；preflight 检查 warehouse |
| R5 | **全量成交** | 假设 bar 量可成交 | 假设卖一/买一深度无限 | 部分成交常见 | Phase 1 接受；**P1** 可选 `ask1_vol` 上限 |
| R6 | **quotes 缺失** | N/A | 降级 last price；涨跌停判断减弱 | 券商仍有效 | feed 监控 + sim 日志标 `source=fallback` |
| R7 | **因子/回测一致性** | 权威 | score 用 patch 时与回测 intraday 不一致 | — | 晋升 sim 前 L3 PASS；可选 weekly **E2** 对账 |
| R8 | **复权** | warehouse 复权 bar | 成交用 **未复权** 现价（正确） | 同左 | 文档说明；PnL 用现价 vs 成本 |

#### 16.10.4 改进优先级（ck-sim / ck-contracts）

| 优先级 | 项 | 包 | 验收 |
|--------|-----|-----|------|
| **P0** | research/sim **同一** `execute_trade()`、`commission`、`slippage` | `ck-contracts.execution` | **E1** `execution_rules_hash()` 一致；单测每笔扣费 |
| **P0** | sim 买入/卖出 **必须**经 `is_tradable()`（涨停/ST/T+1） | 同上 | L2 单测 + sim integration |
| **P1** | 部分成交：`shares <= ask1_vol`（买）/ `bid1_vol`（卖） | `ck-sim` | 小市值 lane 场景测试 |
| **P1** | weekly **E2** reconciliation：sim trades vs research 同期信号 | `ck-validate` | 报告 drift 阈值 |
| **P2** | provisional daily bar 落盘 + ingest 覆盖 | `ck-data` + `ck-market` | DA8 |
| **P2** | 券商 paper / vnpy 接入 | 独立 | 非 Phase 1 |

#### 16.10.5 配置片段（`config/sim/defaults.yaml`）

```yaml
execution:
  # 与 config/research/defaults.yaml 同一数值，由 contracts 读取
  commission_rate: 0.0003
  slippage_rate: 0.001
  use_bid_ask: true          # false 时仅用于 disaster 回退测试

score:
  patch_intraday_from_quotes: true   # §16.9.3
  score_write_path: runtime/scores/

accuracy:
  # Web 展示 sim 账户时附带 disclaimer 文案 key
  disclaimer: sim_not_broker_paper
```

#### 16.10.6 验收（Sim 精度）

| ID | 场景 | 通过标准 |
|----|------|----------|
| SA1 | 同 combo research vs sim | `E1` execution rules hash 相同 |
| SA2 | sim 买入 10 万元 | 现金减少 = 名义金额 + commission（单测） |
| SA3 | 涨停 symbol | sim 买不进；research 同规则 FAIL T1 |
| SA4 | quotes 缺失 | 日志 `source=fallback`；不静默当精确成交价 |
| SA5 | score + patch | 有 quotes 时 scores 含今日 date；warehouse parquet 无今日行 |
| SA6 | Web sim 页 | 展示 `disclaimer`（sim 非实盘预测） |

### 16.11 数据层 + Sim 联合验收索引

§16.8（DA*）与 §16.10.6（SA*）在 **release/v0.1.0** 门禁中：**DA1–DA4 + SA1–SA3** 为 P0；其余 P1。

| ID | 场景 | 通过标准 |
|----|------|----------|
| DA8 | 收盘 provisional bar（P2） | market 写 provisional；次日 ingest 覆盖；research 不读 provisional |

---

## 17. 与主流方案对比、差距与实现路线图

> **目的**：对照 QuantConnect / Qlib / vnpy / 买方典型 workflow，列出 gap；给出 **可逐条勾选** 的实现 ID（`R-xx`）与 **推荐次序**。  
> **原则**：先补「研究结论是否可信、能否复现」，再补「跑得稳」，最后补「接近实盘/买方」。

### 17.1 总评

| 维度 | 相对主流 | 说明 |
|------|----------|------|
| **架构解耦** | ✅ 强于多数 DIY 开源 | 包隔离 + Lane + 独立进程 |
| **A 股执行与校验** | ✅ 强于 Qlib 默认 | L1/L2/L3 + 晋升门禁是亮点 |
| **数据 PIT / 版本** | ⚠️ 弱于买方 | Phase 1 仅 Baostock daily；PIT 后置 |
| **Grid 统计显著性** | ⚠️ 弱于买方 | 须 O6/O7；O6 提至 Wave 1 |
| **实验可复现** | ⚠️ 中等 | manifest 有，缺 data version 绑定 |
| **实盘 / OMS** | ❌ Phase 1 不做 | 与 spec 非目标一致；Wave 4 路线图 |

### 17.2 与主流产品对照

| 能力 | QuantConnect | Qlib | vnpy | 买方典型 | **ck-platform（当前 spec）** |
|------|-------------|------|------|----------|------------------------------|
| 分层 / 回测 live 同路径 | ✅ 强 | 中 | ✅ 强 | ✅ | 中（E1 sim/research；无 live） |
| 数据 PIT | ✅ | 需自建 | 中 | ✅ 强 | Wave 4（R-16） |
| Grid + 多重检验 | 中 | 中 | — | ✅ 强 | Wave 1 O6（R-05） |
| A 股规则 | 需适配 | 需适配 | ✅ | ✅ | ✅ 强 |
| 实验追踪 / 对比 | ✅ | ✅ | — | ✅ | Wave 3（R-13） |
| 任务编排 | 云 | 脚本 | 事件引擎 | Airflow | launchd（够用）+ Wave 2 告警 |
| 实盘 broker | ✅ | ❌ | ✅ | ✅ | Wave 4 路线图（R-19） |
| 校验 / 晋升门禁 | 中 | 弱 | — | ✅ 强 | ✅ 强 |

### 17.3 差距清单（按域）

#### 17.3.1 数据（vs Qlib DataHandler / 万得 PIT）

| ID | 缺口 | 主流做法 | 建议包 |
|----|------|----------|--------|
| R-01 | **Warehouse 数据 lineage** | dataset version 绑 bar | `ck-data` manifest |
| R-02 | **Run 可复现 bundle** | git + data + config hash | `ck-contracts` + `ck-research` manifest |
| R-03 | **Instrument master** | 上市/退市/板块/ST 历史 | `ck-data/instruments` |
| R-04 | **Trading calendar** | 交易所节假日统一 | `ck-data/calendar` |
| R-16 | **PIT 基本面** | as-of ≤ 信号日 | `ck-data` + `ck-validate` P1 |
| R-17 | **幸存者偏差 universe** | 含退市股历史 | `ck-research` universe + validate P2 |
| R-18 | **Vendor 对账** | 多源收盘价 diff | `ck-data` provisional vs ingest |

#### 17.3.2 研究 / 实验（vs Qlib Workflow / MLflow / WorldQuant）

| ID | 缺口 | 主流做法 | 建议包 |
|----|------|----------|--------|
| R-05 | **O6 Deflated Sharpe** | grid 后 deflate | `ck-validate` **S2b 强制** |
| R-06 | **O7 多重检验** | Bonferroni / BH-FDR | `ck-validate` |
| R-08 | **Factor cache 版本化** | 因子名+参数+data version | `ck-research/factors` |
| R-09 | **因子相关性剪枝** | grid 前 corr cap | `ck-research` lane preflight |
| R-10 | **IC / 因子 decay 监控** | rolling IC | `ck-sim` weekly + validate |
| R-13 | **Run 对比 UI** | 多 run Sharpe/DD 并排 | `ck-web` |

#### 17.3.3 执行 / 模拟（vs Lean / vnpy）

| ID | 缺口 | 主流做法 | 建议包 |
|----|------|----------|--------|
| R-07 | **E1 execution 同源 + 佣金** | 同函数扣费 | `ck-contracts.execution` + `ck-sim` |
| R-11 | **E2 回测 vs sim 对账** | weekly reconciliation | `ck-validate` |
| R-12 | **部分成交（深度）** | ask1_vol 上限 | `ck-sim` |
| R-14 | **组合级风控** | 回撤停、行业上限 | `ck-portfolio`（新包） |
| R-15 | **多策略资金分配** | capital allocation | `ck-sim` supervisor |
| R-19 | **Live gateway 路线图** | broker OMS | Phase 3 `ck-live`（仅 spec） |

#### 17.3.4 运维 / 平台

| ID | 缺口 | 主流做法 | 建议包 |
|----|------|----------|--------|
| R-20 | **ingest/market 失败告警** | paging / 通知 | launchd + `ck-web` health |
| R-21 | **统一 health** | `/health` 聚合 | `ck-web` |
| R-22 | **Research 内存预检** | 拒绝 OOM 启动 | `ck-research` preflight |
| R-23 | **SSD DR / backup** | 定期快照 | `docs/operations/backup.md` |
| R-24 | **晋升 audit trail** | 谁何时 promoted | `runtime/audit/promotions.json` |
| R-25 | **Schema migration** | warehouse v1→v2 | `ck-contracts` + 脚本 |
| R-26 | **CI 性能基线** | 回测耗时 regression | `tests/performance/` |

### 17.4 推荐实现次序（Wave 0 → 4）

**排序原则**：① 只依赖 S0–S6 已有架构、无付费数据、无 broker；② 先「结论可信」再「跑得稳」再「像买方」。

```
Wave 0  ── 已在 Plan S0–S6（greenfield 主干）
Wave 1  ── v0.1.0 前必做（研究可信）     ← 当前最值得先做
Wave 2  ── v0.2.x（日常运维稳）
Wave 3  ── v0.3.x（体验 + sim 对账）
Wave 4  ── v1.x（买方数据 + 实盘路线图）
```

#### Wave 0 — 主干（Plan S0–S6，不变）

| 顺序 | 内容 | Plan |
|------|------|------|
| W0-1 | contracts + logd + 层隔离 | S0 |
| W0-2 | ingest + backfill + preflight | S1 |
| W0-3 | Lane + grid + pending_validation | S2 |
| W0-4 | validate T/D/S/L/O1–O5 | S2b |
| W0-5 | 第二 Lane 隔离 | S3 |
| W0-6 | market + sim + E1 + §16.9–16.10 | S4 |
| W0-7 | thin web + acceptance | S5–S6 |

#### Wave 1 — v0.1.0 前追加（**最可实现、收益最大**）

| 序 | ID | 交付 | 依赖 | 估时 |
|----|-----|------|------|------|
| **1** | **R-02** | run `manifest.json` 含 `git_commit`、`config_digest`、`warehouse_snapshot_id`、`execution_rules_hash` | S2 ResultStore | 小 |
| **2** | **R-01** | ingest 写 `${SSD}/warehouse/manifest.json`（ingest_id、domains、row_counts、schema_version） | S1 | 小 |
| **3** | **R-04** | `ck-data calendar` + research/sim 共用交易日 | S1 | 小 |
| **4** | **R-03** | `instruments.parquet`（symbol、list_date、delist_date、board、is_st_history） | S1 cleaner | 中 |
| **5** | **R-05** | **O6 Deflated Sharpe**；grid lane `fail_on` 含 O6 | S2b | 中 |
| **6** | **R-24** | combo 晋升 sim 写 `promotions.json`（combo_id、lane、operator、time、audit_run_id） | S2b + S4 | 小 |
| **7** | **R-07** | E1 + sim 佣金/滑点（§16.10 P0，SA1–SA3） | S0 Task 4 + S4 | 中 |

> **Wave 1 结论**：不碰 Wind/Tushare、不碰 broker，**2–3 周 part-time 可完成**；完成后 grid 结果 **可复现 + 可辩护（O6）+ 可晋升追溯**。

#### Wave 2 — v0.2.x（运维与因子工程）

| 序 | ID | 交付 | 依赖 |
|----|-----|------|------|
| 8 | R-20 | ingest/market 失败 → 日志 ERROR + macOS 通知 / webhook 可选 | launchd |
| 9 | R-21 | `GET /api/health`：last_refresh、quotes mtime、logd、各 lock | S5 |
| 10 | R-25 | warehouse `schema_version` + migration 文档与脚本 | contracts |
| 11 | R-08 | factor cache key = hash(factors, params, warehouse_snapshot_id) | S2 |
| 12 | R-09 | grid 前 factor corr > 0.7 告警或拒绝 | S2 |
| 13 | R-22 | research 启动前估算 panel MB，超阈拒绝 | S2 |
| 14 | R-23 | `docs/operations/backup.md`：warehouse + audit rsync | ops |
| 15 | R-06 | O7 BH-FDR（与 O6 配套） | S2b |

#### Wave 3 — v0.3.x（sim 对账与 UI）

| 序 | ID | 交付 | 依赖 |
|----|-----|------|------|
| 16 | R-11 | `ck-validate reconcile --lane --account`（E2 weekly） | S4 |
| 17 | R-10 | sim 账户 weekly IC 报告 | S4 |
| 18 | R-12 | 部分成交：`min(shares, ask1_vol)` | S4 |
| 19 | R-13 | Web run 对比页（2–5 runs 指标表） | S5 |
| 20 | R-26 | CI performance benchmark（固定小 universe 回测 < N 分钟） | tests |
| 21 | R-18 | provisional close vs Baostock 次日 diff 报告 | §16 DA8 |

#### Wave 4 — v1.x（买方级数据 + 实盘边界）

| 序 | ID | 交付 | 依赖 |
|----|-----|------|------|
| 22 | R-16 | PIT 基本面 + validate P1 | Tushare Pro / Wind |
| 23 | R-17 | 幸存者偏差 universe + validate P2 | R-03 |
| 24 | R-14 | `ck-portfolio` port 旧 `risk/manager` | 新包 |
| 25 | R-15 | supervisor 多账户资金权重 | ck-sim |
| 26 | R-19 | **`ck-live` 设计 spec only**：gateway 抽象、vnpy Phase 3，不实现 | 文档 |

### 17.5 验收 ID（Roadmap）

| ID | Wave | 场景 | 通过标准 |
|----|------|------|----------|
| RB1 | 1 | 重跑同 run_id 配置 | manifest 中 `warehouse_snapshot_id` 一致则 trades hash 一致 |
| RB2 | 1 | grid top combo | O6 FAIL 则 summary 不可晋升 |
| RB3 | 1 | 晋升 sim | `promotions.json` 有记录且 audit_run_id 指向 PASS |
| RB4 | 2 | ingest 失败 | 60s 内 health 显示 stale + 告警触发 |
| RB5 | 2 | 两 factor corr=0.95 | grid preflight WARN/拒绝 |
| RB6 | 3 | weekly E2 | reconcile 报告 drift < 配置阈值 |
| RB7 | 4 | PE 因子 lane | P1 检查 as-of ≤ signal_date |

**v0.1.0 release 门禁追加**：Wave 0 全绿 + **RB1–RB3**（Wave 1 核心）。

### 17.6 与 Plan 的映射

| Wave | Spec §17 ID | Implementation Plan |
|------|-------------|---------------------|
| 1 | R-01–R-07, R-24 | **Phase S7**（见 plan `2026-06-13-ck-platform-greenfield.md`） |
| 2 | R-06, R-08–R-09, R-20–R-23, R-25 | Phase S8 |
| 3 | R-10–R-13, R-18, R-26 | Phase S9 |
| 4 | R-14–R-19 | Phase S10（含 `ck-live` 设计 doc） |

### 17.7 当前建议：先做什么

**若只开一条线**：按 Wave 1 顺序 **R-02 → R-01 → R-04 → R-05 → R-07 → R-24**（R-03 可与 R-04 并行）。

**若 S0 尚未开工**：仍从 **S0 Task 1** 开始；Wave 1 任务 **挂接在 S2/S2b/S4**，不阻塞骨架。

**刻意后置**：PIT（R-16）、vnpy/live（R-19）、组合风控（R-14）— 依赖付费数据或实盘决策，避免分散 Phase 1 精力。

---

**下一步**：按 `docs/superpowers/plans/2026-06-13-ck-platform-greenfield.md` 从 **S0 Task 1** 开工；**v0.1.0 前完成 Wave 1（§17.4）**；Wave 2+ 按 S8–S10 迭代。
