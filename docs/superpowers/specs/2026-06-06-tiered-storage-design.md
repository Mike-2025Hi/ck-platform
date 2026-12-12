# 分层存储架构设计（本机热数据 + SSD 冷数据）

**日期**: 2026-06-06  
**状态**: 设计完成，待 Implementation Plan

---

## 1. 背景与目标

### 1.1 问题

quant-engine 数据量即将超出本机合理承载范围：

| 数据类型 | 当前位置 | 当前大小 | 未来估算 |
|----------|----------|----------|----------|
| 日线 warehouse | 本机 `data/warehouse/daily` | 681 MB | ~3–5 GB（全 A 跑满） |
| 分钟线 15min 全 A | 未入库 | xianyu zip 2.8 GB | parquet ~15–80 GB |
| 回测 runs（ResultStore） | 本机 `data/auto_research/runs` | 空 | ~18–73 GB/年（取决于 combo 数与频率） |
| 因子分析输出 | 本机 `data/factors` | ~1 MB | 多次运行累积 |
| qlib | 未建 | — | 10 GB+ |
| xianyu 原始 CSV | SSD 已有 | 9.2 GB | 只读归档 |

本机可用 ~283 GB，无法同时承载分钟线全量 + 回测历史 + 开发环境。

### 1.2 目标

1. **本机**：日更热数据（daily、scores、logs、FactorKB 索引）— SSD 偶尔拔盘时 web/日更仍可用。
2. **SSD（OWC4T，长期挂载）**：分钟线、回测记录、分析产物、pre-2020 日线归档、qlib。
3. **配置化路径**：消除 `data/warehouse` 硬编码，支持 `.env` 覆盖。
4. **Phase 1 全量交付**：配置层、目录初始化、15min 导入、pre-2020 归档、模块迁移、Web/CLI 查询、手动清理接口。

### 1.3 已确认约束（Brainstorming 结论）

| 决策 | 选择 |
|------|------|
| SSD 使用模式 | 长期插着，偶尔拔掉 |
| 分钟线 Phase 1 | 全 A 股 **15min** 历史，从 xianyu zip 导入 |
| 回测保留策略 | **默认永久保留**；提供按天数清理接口，**仅用户主动触发**，不自动删 |
| Phase 1 范围 | 全部（配置 + 导入 + 迁移 + Web + purge + pre-2020） |

### 1.4 与现有设计的关系

- 延续 `docs/superpowers/specs/2026-06-03-data-storage-scoring-upgrade-design.md` 的 warehouse 分片格式（daily 按 `{year}/{month}.parquet`）。
- 本设计**新增**：分钟线分根、SSD 冷路径、archive 日线、ResultStore 外置、清理 CLI。
- 不改动评分管道业务逻辑，仅改数据根路径与扩展读取。

---

## 2. 方案选型

### 2.1 候选方案

| 方案 | 描述 | 结论 |
|------|------|------|
| A. Symlink | 本机 `data/` symlink 到 SSD | ❌ 无法区分 daily/minute；断链难排查 |
| B. 双根路径 + 配置层 | `StoragePaths` + `Warehouse` 分 `daily_root` / `minute_root` | ✅ **采用** |
| C. 独立 DataStore 服务 | 所有 I/O 经统一抽象层 | ❌ Phase 1 过度设计 |

### 2.2 采用方案 B 的理由

- 与现有 `config.py` + Pydantic 模式一致。
- 热/冷分离明确，可单测 mock。
- 改动集中在路径注入，不引入新运行时服务。

---

## 3. 目录布局

### 3.1 本机（热数据）

```text
~/Projects/quant-engine/data/
├── warehouse/
│   ├── daily/              # 2020+ Baostock 前复权，日更写入
│   ├── scores/
│   └── fundamentals/
├── auto_research/
│   └── kb.parquet          # 组合知识库索引（体积小，留本机）
├── cache/
│   └── latest_run.json     # 最近一次 auto_research run 摘要（Web 降级）
└── logs/
```

### 3.2 SSD（冷/大体积）

```text
/Volumes/OWC4T/quant-data/
├── warehouse/
│   ├── minute/
│   │   └── 15/{symbol}/{YYYY-MM}.parquet
│   └── archive/
│       └── daily_pre2020/{year}/{month:02d}.parquet
├── backtest/
│   └── runs/{YYYY-MM-DDTHH_MM}_{mode}/
│       ├── manifest.json
│       ├── results.parquet
│       └── details/{combo_id}.json.gz
├── analysis/
│   └── factors/            # report.html, charts/, synthetic_weights.json
├── qlib/                   # 预留，与 settings.yaml qlib.provider_uri 对齐
├── raw/                    # symlink，不移动已有 xianyu 目录
│   ├── xianyu_astock_2000-2026 -> /Volumes/OWC4T/xianyu_astock_2000-2026
│   └── minute_zip -> .../xianyu_astock_2000-2026_min/.../Stock_15min_2000-now
└── meta/
    └── storage_manifest.json
```

### 3.3 数据流

```
Baostock 日更 ──────────────────────────► 本机 warehouse/daily/
xianyu 15min zip ──import──────────────► SSD warehouse/minute/15/
xianyu 不复权 CSV ──import─────────────► SSD warehouse/archive/daily_pre2020/
auto_research ──ResultStore.save_run───► SSD backtest/runs/
                                      └──► 本机 cache/latest_run.json（摘要）
run_factor_analysis ───────────────────► SSD analysis/factors/
回测读日线 2020+ ──────────────────────► 本机 daily/
回测读日线 2000+ ──load_daily_extended──► 本机 daily/ + SSD archive 合并
回测读 15min ──────────────────────────► SSD minute/15/
```

---

## 4. 配置层

### 4.1 settings.yaml

```yaml
storage:
  ssd_root: "/Volumes/OWC4T/quant-data"
  local_root: "data"           # 相对 PROJECT_ROOT
  require_ssd: false           # true: 冷数据操作在 SSD 不可用时 hard fail
```

### 4.2 环境变量（.env 覆盖）

```bash
QUANT_SSD_ROOT=/Volumes/OWC4T/quant-data
QUANT_LOCAL_ROOT=data
QUANT_REQUIRE_SSD=false
```

### 4.3 StoragePaths（新模块 `quant_engine/data/paths.py`）

| 属性 / 方法 | 路径 |
|-------------|------|
| `daily_root` | `{PROJECT_ROOT}/{local_root}/warehouse` |
| `minute_root` | `{ssd_root}/warehouse/minute` |
| `archive_daily_root` | `{ssd_root}/warehouse/archive/daily_pre2020` |
| `backtest_root` | `{ssd_root}/backtest` |
| `analysis_root` | `{ssd_root}/analysis` |
| `qlib_root` | `{ssd_root}/qlib` |
| `kb_path` | `{PROJECT_ROOT}/{local_root}/auto_research/kb.parquet` |
| `latest_run_cache` | `{PROJECT_ROOT}/{local_root}/cache/latest_run.json` |
| `meta_path` | `{ssd_root}/meta/storage_manifest.json` |
| `ssd_available()` | `Path(ssd_root).exists()` 且可写 |

单例访问：`get_storage_paths() -> StoragePaths`，内部读 `get_config().storage`。

### 4.4 Warehouse 改动

```python
class Warehouse:
    def __init__(self, root_dir: str | Path | None = None, *, paths: StoragePaths | None = None):
        self._paths = paths or get_storage_paths()
        self.root = Path(root_dir) if root_dir else self._paths.daily_root
        self._minute_root = self._paths.minute_root
```

- `save_daily` / `load_daily` / `save_scores` 等 → `self.root`（本机 daily 根）
- `save_minute` / `load_minute` → `self._minute_root / frequency / symbol / ...`
- 新增 `load_daily_extended(symbols, start_date, end_date)`：
  - 若 `start_date >= 2020-01-01`：等同 `load_daily`
  - 若更早：读 SSD archive + 本机 daily，`pd.concat` 去重 `(symbol, date)`

---

## 5. 数据导入

### 5.1 初始化：`scripts/init_storage.py`

- 创建 SSD 目录树（§3.2）
- 创建 `raw/` 下 symlink 指向现有 xianyu 路径（若不存在）
- 初始化 `meta/storage_manifest.json`：

```json
{
  "version": 1,
  "minute_15_import": { "completed_years": [], "last_updated": null },
  "daily_archive_import": { "completed_codes": [], "last_updated": null },
  "last_purge": null
}
```

### 5.2 15min 导入：`scripts/import_xianyu_minute.py`

| 项 | 说明 |
|----|------|
| 输入 | `{raw}/minute_zip/{YYYY}_15min.zip` |
| 输出 | `{minute_root}/15/{symbol}/{YYYY-MM}.parquet` |
| Schema | date, time, symbol, open, high, low, close, volume, amount（与 `MinuteSource` 对齐） |
| symbol | 6 位代码 → `.SH` / `.SZ`（6/9 开头 → SH，其余 SZ） |
| 断点续传 | manifest `minute_15_import.completed_years` |
| 幂等 | 已完成年份 skip；`--force` 覆盖 |
| Phase 1 | 仅 15min，不导入 5/30/60 |

首包需探针确认 zip 内 CSV 列名（实现第一步 read one zip）。

### 5.3 pre-2020 日线归档：`scripts/import_xianyu_daily_archive.py`

| 项 | 说明 |
|----|------|
| 输入 | xianyu `不复权/{code}.csv` |
| 输出 | `{archive_daily_root}/{year}/{month:02d}.parquet` |
| 列映射 | 日期→date, 开盘价→open, …, 涨幅%→pct_chg, 滚动市盈率→pe_ttm, 市净率→pb_mrq |
| 过滤 | 仅 `date < 2020-01-01` 的行写入 archive |
| 校验 | 与 warehouse 2020+ 重叠区间 pct_chg 抽样对比（已有验证：100% 一致） |
| 断点续传 | manifest `daily_archive_import.completed_codes` |
| 价格口径 | xianyu 不复权；archive 存不复权原始价。`load_daily_extended` 与 warehouse 前复权合并时，2020 边界由 warehouse 覆盖（keep last） |

> **注**：warehouse 2020+ 为 Baostock 前复权；archive 2020 前为 xianyu 不复权。跨 2020 边界回测时，因子基于收益率的计算仍一致；绝对价格类因子在边界附近可能有跳变。Phase 1 接受此限制；后续可用 xianyu 复权因子目录校准。

---

## 6. 模块迁移

### 6.1 ResultStore

- 默认 `data_dir = get_storage_paths().backtest_root`
- `save_run` 完成后：
  1. 写 SSD run 目录（不变）
  2. 写本机 `cache/latest_run.json`：run_id, created_at, n_combos, top-5 sharpe 摘要
- `settings.yaml`：`auto_research.data_dir` 改为 `{ssd}/backtest`（或废弃该字段，统一走 `storage`）

### 6.2 run_factor_analysis.py

- 默认 `--output` / `--html` / `--charts` 指向 `{analysis_root}/factors/`

### 6.3 auto_research/orchestrator

- `_scan_date_range` / `_discover_consistent_symbols`：使用 `load_daily_extended`
- SSD 不可用时：跳过新 run 写入，log error（不 fallback 本机）

### 6.4 web/server.py

- auto-research API：`ResultStore(data_dir=paths.backtest_root)`
- `GET /api/auto/runs`：SSD 在线 → 完整列表；离线 → 仅 `latest_run.json` + `{ "ssd_required": true }`
- 现有 `Warehouse(BASE_DIR / "data" / "warehouse")` → `Warehouse()` 使用默认 paths

### 6.5 其他

| 文件 | 改动 |
|------|------|
| `MinuteSource` | 构造时传入带 minute_root 的 Warehouse |
| `factor_hub/pipeline.py` | 可选大矩阵写 `{analysis_root}/factor_matrix/` |
| `config/settings.yaml` | 新增 `storage`；`qlib.provider_uri` → `{ssd}/qlib` |
| `.env.example` | 补充 QUANT_SSD_ROOT 等 |

---

## 7. 清理接口（仅用户主动）

### 7.1 CLI

```bash
# 预览
python -m quant_engine storage purge --target runs --older-than 90 --dry-run
python -m quant_engine storage purge --target analysis --older-than 90 --dry-run

# 执行（必须显式 confirm）
python -m quant_engine storage purge --target runs --older-than 90 --confirm
```

| 规则 | 说明 |
|------|------|
| `--target runs` | 删 `backtest/runs/` 下 `manifest.created_at` 早于 N 天的目录 |
| `--target analysis` | 删 `analysis/factors/` 下 mtime 早于 N 天的内容 |
| `--target minute` | Phase 1 **不支持**（分钟线不删） |
| 无 cron | 绝不自动清理 |
| 审计 | 更新 `meta/storage_manifest.json` 的 `last_purge` |

### 7.2 Web（Phase 1 可选）

- `POST /api/storage/purge` 可推迟到 Phase 2；Phase 1 仅 CLI 满足「用户主动」要求。

---

## 8. 错误处理

| 场景 | 行为 |
|------|------|
| SSD 未挂载 + 读 minute/archive/runs | `StorageUnavailableError`，消息含 `ssd_root` 路径 |
| SSD 未挂载 + 日更 / scores / web 首页 | 正常 |
| SSD 未挂载 + auto_research 新 run | 拒绝写入，log warning |
| SSD 未挂载 + import 脚本 | exit 1 + 提示先挂载 |
| `require_ssd=true` + SSD 不可用 | 所有冷数据操作 hard fail |
| 导入中断 | manifest 断点续传，重新运行 skip 已完成 |

---

## 9. 测试计划

| 测试 | 内容 |
|------|------|
| `test_storage_paths.py` | 路径解析、env 覆盖、ssd_available mock |
| `test_warehouse_dual_root.py` | minute 写 SSD 根、daily 写本机根 |
| `test_load_daily_extended.py` | 跨 2020 边界合并、去重 |
| `test_result_store_ssd.py` | save_run 写 SSD + latest_run cache |
| `test_storage_purge.py` | dry-run 不删、confirm 删、minute 拒绝 |
| `test_import_minute_fixture.py` | 小 zip fixture 幂等导入 |

---

## 10. Phase 1 交付清单

- [ ] `StoragePaths` + `StorageConfig` + `settings.yaml` + `.env.example`
- [ ] `scripts/init_storage.py`
- [ ] `scripts/import_xianyu_minute.py`
- [ ] `scripts/import_xianyu_daily_archive.py`
- [ ] `Warehouse` 双根 + `load_daily_extended`
- [ ] `ResultStore` / orchestrator / factor analysis / web 路径迁移
- [ ] `python -m quant_engine storage purge` CLI
- [ ] 单元测试（§9）
- [ ] Implementation Plan（writing-plans skill）

---

## 11. 非目标（Phase 1 不做）

- 5min / 30min / 60min 导入
- 自动 retention / cron 清理
- 整个项目迁移到 SSD
- xianyu CSV 复制到项目目录（仅 symlink）
- Web purge UI（可 Phase 2）
- archive 2020 前转前复权（接受不复权 + 2020 边界拼接）

---

## 12. 存储量参考

| 项目 | 估算 |
|------|------|
| 15min parquet 全 A | 15–80 GB |
| pre-2020 daily archive | ~2–4 GB |
| 回测 runs（1 年，保守） | ~18 GB |
| 本机 daily 热数据 | < 5 GB |
| SSD 总可用 | 3.6 TB |
