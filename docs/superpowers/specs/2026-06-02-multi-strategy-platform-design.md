# Quant-Engine 多策略平台设计

> 日期: 2026-06-02
> 状态: Draft
> 范围: 9大门派策略 + 因子池扩展 + 引擎升级 + 数据层 + 风控

---

## 1. 整体架构

### 1.1 设计决策

| 决策 | 选择 | 理由 |
|------|------|------|
| 架构模式 | 因子-策略分层 (方案B) | 因子只写一次全策略复用，可组合性强 |
| 股票池 | 全市场 (~5000只) | 从现有8个概念板块扩展到申万全行业 |
| 数据源 | spec写理想态，实施时看实际 | 未来需接入付费API |
| 策略关系 | 独立模式 + 组合模式双轨 | |
| 调仓频率 | 日/周/月统一 + 事件驱动单独设计 | |
| 因子系统 | 按类型分层(量价/基本面/情绪/事件/另类) | 不跟门派绑定，自由组合 |
| spec颗粒度 | 伪代码直达实现级别 | |

### 1.2 架构图

```
┌──────────────────────────────────────────────────────────────────┐
│                        Strategy Registry                          │
│  strategy_id → {name, factors[], rank_method, top_k, freq, risk} │
├──────────┬──────────┬──────────┬──────────┬──────────┬──────────┤
│ 趋势交易  │ 龙头战法  │ 多因子   │ 事件驱动  │ 均值回归  │ 行业轮动  │
│ 小市值   │ 可转债   │ 资金流   │ （未来扩展）                       │
├──────────┴──────────┴──────────┴──────────┴──────────┴──────────┤
│                                                                  │
│  每个策略 = factor_selectors + composite_method + rebalance_rule │
│  输出 → unified signal DataFrame (date × symbol, value 0~1)     │
│                                                                  │
├──────────────────────────────────────────────────────────────────┤
│                       Factor Pool (5 categories)                  │
│                                                                  │
│  量价因子(57)  │  基本面因子(36)  │  情绪因子(25)                   │
│  事件因子(21)  │  另类因子(29)    │                                │
│                                                                  │
│  统一接口: compute(df, **params) → pd.Series                     │
│  因子计算一次，所有策略共享                                        │
│                                                                  │
├──────────────────────────────────────────────────────────────────┤
│                    Backtest Engine (升级 runner.py)               │
│                                                                  │
│  新增能力:                                                        │
│  - 日/周/月 多频率调度 + scheduler                               │
│  - 事件驱动模式（非固定频率，sparse signal）                      │
│  - 独立模式 vs 组合模式 双轨                                      │
│  - 因子预计算缓存 (DuckDB/Parquet)                                │
│                                                                  │
├──────────────────────────────────────────────────────────────────┤
│                 Sim Trading (升级 sim_trading/)                   │
│                                                                  │
│  - 多策略多账户并行                                               │
│  - 统一信号排名器（组合模式时跨策略竞争）                          │
│  - 可转债 T+0 适配                                               │
│                                                                  │
└──────────────────────────────────────────────────────────────────┘
```

### 1.3 核心数据流

```
DataHub (多Provider) → 原始数据
  → FactorPipeline (预计算全时间轴) → factor_matrix.parquet
    → BacktestRunner (切片+排序+执行) → 权益曲线+报告
    → SimTradingManager (实时切片+下单) → 模拟账户
```

---

## 2. 因子池 (5类 168个)

因子池是唯一真相源。所有因子在回测/模拟开始前预计算一次，存入 `pd.DataFrame(index=dates, columns=MultiIndex(symbol, factor_name))`。

### 2.1 量价因子 (57个)

#### 现有保留 (17)
`momentum_5d`, `momentum_10d`, `momentum_20d`, `MACD_hist`, `price_vs_ma20`, `price_vs_ma60`, `price_vs_ma120`, `price_vs_ma250`, `LongMASlope`, `MultiTimeframeScore`, `RSI_14`, `BBPosition`, `RecentHigh_30d`, `VolRatio`, `VolPriceSignal`, `NetBuyingPressure`

#### 涨停/龙头相关 (7)
| 因子名 | 计算 | 伪代码 |
|--------|------|--------|
| `LimitUpDetection` | 是否涨停 | `close == high == prev_close * limit_rate` |
| `LimitDownDetection` | 是否跌停 | `close == low == prev_close * (1 - limit_rate)` |
| `ConsecutiveLimitUp` | 连续涨停天数 | `count consecutive days where LimitUpDetection=True` |
| `SealAmountRatio` | 封单金额/流通市值 | `seal_amount / float_mv` |
| `FirstSealTime` | 首次封板时间(分) | `first_tick_time where price == limit_up_price - 9:30` |
| `OpenToSealRatio` | 炸板次数/封板时间 | `break_count / total_sealed_minutes` |
| `LimitUpType` | 涨停类型 | `if open==high==low==close: '一字板' elif open==high: 'T字板' elif break_count==0: '硬板' else: '烂板'` |

#### 技术指标增强 (17)
| 因子名 | 计算 | 伪代码 |
|--------|------|--------|
| `ADX` | 趋势强度(14) | `ta.ADX(high, low, close, 14)` |
| `AroonOscillator` | Aroon方向 | `AroonUp(25) - AroonDown(25)` |
| `CMO` | 钱德动量(14) | `100 * (su - sd) / (su + sd) where su=sum(gain), sd=sum(loss)` |
| `WPR` | 威廉%R(14) | `(highest(14)-close)/(highest(14)-lowest(14)) * -100` |
| `HullMA_Diff` | Hull均线差分 | `HMA(close, 20) / close - 1` |
| `KAMA_Diff` | Kaufman自适应均线 | `KAMA(close, 10, 2, 30) / close - 1` |
| `MADisparity` | 短期vs长期均线差 | `MA(5)/MA(60) - 1` |
| `SAR_Signal` | 抛物线SAR方向 | `+1 if PSAR < close else -1` |
| `InsideDay` | 内含日 | `high < prev_high and low > prev_low` |
| `OutsideDay` | 外包日 | `high > prev_high and low < prev_low` |
| `ChaikinMF` | 蔡金资金流 | `sum(A_D * volume, 21) / sum(volume, 21) where A_D = ((close-low)-(high-close))/(high-low)` |
| `OBV_Ratio` | OBV变化率 | `(OBV - MA(OBV,20)) / std(OBV,20)` |
| `VWAP_Distance` | VWAP偏离 | `(close - VWAP) / VWAP` |
| `PVT` | 价量趋势斜率 | `slope of cumulative(return * volume) over 20d` |
| `ForceIndex` | 力量指数 | `EMA((close-prev_close)*volume, 13)` |
| `VolumeBreakout` | 放量突破 | `volume / rolling_max(volume, 20)` |
| `CumulativeReturn_5d` | 5日累计收益 | `prod(1+daily_return[-5:]) - 1` |

#### 波动与风险指标 (7)
| 因子名 | 计算 | 伪代码 |
|--------|------|--------|
| `DownsideVolatility` | 下行波动率 | `std(min(daily_return, 0), 60)` |
| `IdiosyncraticVol` | 特质波动率 | `std(residual from CAPM regression vs SH_index, 60)` |
| `RollingBeta` | 滚动Beta | `beta(returns, index_returns, 60)` |
| `RollingSharpe` | 滚动夏普 | `mean(returns, 60) / std(returns, 60)` |
| `MaxDD_60d` | 60日最大回撤 | `min(cumret - cummax(cumret))` |
| `TailRisk` | 尾部风险 | `mean(bottom_5pct of daily_returns, 60)` |
| `Skewness_20d` | 20日偏度 | `skew(daily_returns, 20)` |
| `Kurtosis_20d` | 20日峰度 | `kurtosis(daily_returns, 20)` |

#### 流动性/容量指标 (4)
| 因子名 | 计算 | 伪代码 |
|--------|------|--------|
| `TurnoverRate` | 换手率 | `volume / float_shares` |
| `AmihudIlliquidity` | 非流动性 | `mean(abs(return)/amount * 10^8, 20)` |
| `DailyRange` | 日内振幅 | `(high - low) / prev_close` |
| `PricePosition` | 60日价位 | `(close - low_60) / (high_60 - low_60)` |

#### 反转/行为信号 (5)
| 因子名 | 计算 | 伪代码 |
|--------|------|--------|
| `GapReturn` | 开盘跳空 | `(open - prev_close) / prev_close` |
| `IntradayReversal` | 日内反转度 | `(close - open) / (high - low)` if range>0 else 0 |
| `UpDaysRatio` | 上涨天数占比 | `count(return>0, 20) / 20` |
| `StreakCount` | 连涨/连跌天数 | `+count_if consecutive_up else -count_if consecutive_down` |
| `SectorRelativeStrength` | 行业相对强度 | `stock_return - sector_mean_return` |

### 2.2 基本面因子 (36个)

#### 估值因子 (8)
| 因子名 | 计算 | 伪代码 |
|--------|------|--------|
| `PE_TTM` | 滚动市盈率 | `total_mv / net_profit_ttm` |
| `PE_PctRank` | PE历史分位 | `percentile_rank(PE_TTM, 5yr_history, ascending=True)` |
| `PB` | 市净率 | `total_mv / book_value` |
| `PB_PctRank` | PB历史分位 | `percentile_rank(PB, 5yr_history, ascending=True)` |
| `PS_TTM` | 市销率 | `total_mv / revenue_ttm` |
| `EV_to_EBITDA` | 企业价值倍数 | `(total_mv + total_debt - cash) / EBITDA_ttm` |
| `EarningsYield` | 盈利收益率 | `1 / PE_TTM` |
| `PEG` | 市盈增长比 | `PE_TTM / profit_growth_yoy` |

#### 质量因子 (14)
| 因子名 | 计算 | 伪代码 |
|--------|------|--------|
| `ROE_TTM` | 净资产收益率 | `net_profit_ttm / avg_equity` |
| `ROE_Stability` | ROE稳定性 | `std(ROE of last 4 quarters)` |
| `GrossMargin` | 毛利率 | `(revenue - cogs) / revenue` |
| `NetProfitMargin` | 净利率 | `net_profit / revenue` |
| `OCF_to_Profit` | 现金流/利润 | `operating_cf / net_profit` |
| `DebtRatio` | 资产负债率 | `total_liability / total_asset` |
| `FCF_Yield` | 自由现金流收益率 | `(operating_cf - capex) / total_mv` |
| `AssetTurnover` | 总资产周转率 | `revenue / avg_total_asset` |
| `InventoryTurnover` | 存货周转率 | `cogs / avg_inventory` |
| `ReceivableTurnover` | 应收周转率 | `revenue / avg_receivables` |
| `AccrualsRatio` | 应计利润占比 | `(net_profit - operating_cf) / total_asset` |
| `NetProfitAttributable` | 归母净利占比 | `profit_to_parent / net_profit` |
| `QuickRatio` | 速动比率 | `(current_asset - inventory) / current_liability` |
| `InterestCover` | 利息覆盖倍数 | `EBIT / interest_expense` |

#### 成长因子 (7)
| 因子名 | 计算 | 伪代码 |
|--------|------|--------|
| `RevenueGrowth_YoY` | 营收同比 | `revenue_ttm / revenue_ttm_ly - 1` |
| `ProfitGrowth_YoY` | 净利同比 | `net_profit_ttm / net_profit_ttm_ly - 1` |
| `ProfitGrowth_QoQ` | 净利环比 | `net_profit_q / net_profit_prev_q - 1` |
| `RND_to_Revenue` | 研发投入比 | `rnd_expense / revenue` |
| `Capex_to_Revenue` | 资本支出比 | `capex / revenue` |
| `ExpectedGrowth` | 分析师一致预期 | (远期，需付费数据) |
| `PEG_Rank` | PEG历史分位 | `percentile_rank(PEG, 5yr)` |

#### 每股指标 (4)
| 因子名 | 计算 | 伪代码 |
|--------|------|--------|
| `EPS_TTM` | 每股收益 | `net_profit_ttm / total_shares` |
| `BPS` | 每股净资产 | `book_value / total_shares` |
| `CFPS` | 每股自由现金流 | `fcf / total_shares` |
| `DividendYield` | 股息率 | `dividend_per_share / close` |

#### 市值/风格 (3)
| 因子名 | 计算 | 伪代码 |
|--------|------|--------|
| `TotalMV` | 总市值 | `close * total_shares` |
| `FloatMV` | 流通市值 | `close * float_shares` |
| `BookToPrice` | 净资产/市值 | `book_value / total_mv` |

### 2.3 情绪因子 (25个)

#### 市场情绪 (8)
| 因子名 | 计算 | 伪代码 |
|--------|------|--------|
| `MarketSentiment` | 市场情绪 | `全市场涨停家数 / 全市场跌停家数` |
| `LimitUpRatio` | 涨停比率 | `全市场涨停家数 / 全市场股票数` |
| `BlastRate` | 炸板率 | `炸板家数 / 涨停尝试家数` |
| `YestLimitUpPremium` | 昨日涨停今开溢价 | `mean(昨日涨停股今日开盘涨跌幅)` |
| `YestLimitUpClosePremium` | 昨日涨停今收溢价 | `mean(昨日涨停股今日收盘涨跌幅)` |
| `UpgradeRate` | 连板晋级率 | `昨日N板今日N+1板数量 / 昨日N板数量` |
| `HeightPeak` | 最高连板数 | `max(全市场连板天数)` |
| `SpreadBreadth` | 涨跌广度 | `(上涨家数 - 下跌家数) / 总家数` |

#### 情绪周期 (2)
| 因子名 | 计算 | 伪代码 |
|--------|------|--------|
| `EmotionCyclePhase` | 情绪周期阶段 | 冰点(晋级率<20%, 炸板率>50%) / 复苏 / 高潮(晋级率>60%) / 退潮 |
| `GreedFearIndex` | 贪婪恐惧指数 | 多维度 Z-score 合成 |

#### 龙虎榜 (5)
| 因子名 | 计算 | 伪代码 |
|--------|------|--------|
| `InstitutionSeatRatio` | 机构席位占比 | `机构买入 / 龙虎榜总买入` |
| `FamousTraderSeatRatio` | 知名游资占比 | `知名游资买入 / 龙虎榜总买入` |
| `SeatNetFlow` | 席位净买入 | `总买入 - 总卖出` |
| `SeatConcentration` | 席位集中度 | `Top5席位买入 / 总买入` |
| `InflowOutflowRatio` | 主力资金比 | `(超大单净流入+大单净流入) / abs(小单净流入)` |

#### 龙头识别 (7)
| 因子名 | 计算 | 伪代码 |
|--------|------|--------|
| `LeadStockConfirmScore` | 龙头确认分 | 综合连板高度+封板时间+封单比+板块带动性 |
| `DragonHeadSwitch` | 龙头切换信号 | 同一题材内龙二涨停强度反超龙一 |
| `T_1_Volume` | 前日天量 | 前一日涨停股当日成交量 / 前日成交量 |
| `FakeBreakCount` | 冲板失败次数 | 日内触及涨停后回落次数 |
| `MarketMicroStructure` | 微观结构分 | 封单密度+排板速度+撤单率合成 |
| `SectorHeat` | 板块热度 | 板块内涨停家数 / 板块总家数 |
| `RetailPanicIndex` | 散户恐慌指数 | 跌停家数 × 跌幅超5%家数 / 总家数 |

#### 舆情 (3, 远期)
| 因子名 | 计算 | 伪代码 |
|--------|------|--------|
| `HeatIndex` | NLP舆情热度 | 主流财经媒体/论坛标题情感打分 |
| `RetailAttention` | 散户关注度 | 雪球/东财讨论热度变化率 |
| `SocialBuzz` | 社交热度 | 微博/微信/股吧讨论量 Z-score |

### 2.4 事件因子 (21个)

#### 业绩/公告类 (4)
| 因子名 | 计算 | 伪代码 |
|--------|------|--------|
| `EarningsSurprise` | 业绩超预期 | `(实际利润 - 预期利润) / abs(预期利润)` |
| `UnexpectedAnnounce` | 超预期公告 | `bool: EarningsSurprise > 0.2` |
| `HDSEvent` | 高送转预案 | 预案公告日标记 |
| `HDSPipelineStage` | 高送转阶段 | 0无 / 1预案 / 2股东大会通过 / 3实施 |

#### ST/退市 (3)
| 因子名 | 计算 | 伪代码 |
|--------|------|--------|
| `STRemovalProb` | 摘帽概率 | 距满足摘帽条件的天数倒数 |
| `STRisk` | 被ST风险 | `bool: 营收<1亿 or 净资产<0 or 审计非标` |
| `DelistingRisk` | 退市风险 | `bool: STRisk=True and 持续恶化` |

#### 增减持/回购 (5)
| 因子名 | 计算 | 伪代码 |
|--------|------|--------|
| `BuybackAnnounce` | 股份回购 | 公告日标记 + 回购金额/流通市值 |
| `MajorSHIncrease` | 大股东增持 | 公告日标记 + 增持比例 |
| `MajorSHDecrease` | 大股东减持 | 公告日标记(负向) + 减持比例 |
| `PledgeRisk` | 质押风险 | `bool: 大股东质押>80%` |
| `PledgeChange` | 质押变化 | 大股东质押比例变化率 |

#### 其他事件 (9)
| 因子名 | 计算 | 伪代码 |
|--------|------|--------|
| `UnlockEvent` | 解禁事件 | 距下次大额解禁天数 |
| `UnlockRatio` | 解禁比例 | 解禁股数 / 流通股数 |
| `IndexInclusion` | 指数调仓 | (远期，需中证指数公司数据) |
| `LawsuitEvent` | 重大诉讼 | 公告日标记 |
| `MA_Announce` | 并购重组 | 公告日标记 |
| `RightsIssue` | 配股公告 | 公告日标记 |
| `AOIP_Listing` | IPO限售到期 | 到期日标记 |
| `DividendAnnounce` | 分红预案 | 公告日标记 |
| `HaltEvent` | 停复牌 | 停牌开始/结束日标记 |

### 2.5 另类因子 (29个)

#### 北向资金 (5)
| 因子名 | 计算 | 伪代码 |
|--------|------|--------|
| `NorthboundNetBuy` | 北向净买入 | `当日北向净买入额 / 流通市值` |
| `NorthboundCumFlow` | 北向累计净买入 | `sum(NorthboundNetBuy, N)` |
| `NorthboundHoldingRatio` | 北向持仓占比 | `北向持仓 / 流通市值` |
| `NorthboundHoldChangeRate` | 北向持仓变化 | `(当期持仓 - 上期持仓) / 上期持仓` |
| `NorthboundActiveFlow` | 主动(剔除被动)资金流向 | (远期，需剔除指数调仓日被动买入) |

#### 两融数据 (2)
| 因子名 | 计算 | 伪代码 |
|--------|------|--------|
| `MarginBuyRatio` | 融资买入占比 | `两融买入额 / 成交额` |
| `MarginBalanceChange` | 融资余额变化 | `(当日融资余额 - 前日) / 前日` |

#### 大宗交易 (2)
| 因子名 | 计算 | 伪代码 |
|--------|------|--------|
| `BlockTradeDiscount` | 大宗折价率 | `(大宗价 - 收盘价) / 收盘价` |
| `BlockTradeAmount` | 大宗成交额 | 当日大宗成交额 |

#### 可转债专用 (9)
| 因子名 | 计算 | 伪代码 |
|--------|------|--------|
| `CB_Price` | 转债价格 | 收盘价 |
| `CB_PremiumRate` | 转股溢价率 | `(转债价格 / 转股价值) - 1` |
| `CB_DoubleLowScore` | 双低得分 | `price分位数 + premium_rate分位数` |
| `CB_Delta` | Delta | `Δ转债价格 / Δ正股价格` |
| `CB_YTM` | 到期收益率 | 如持有到期，按债券计算的年化收益 |
| `CB_DownwardTriggerDist` | 距下修触发价 | `(正股价 - 下修触发价) / 下修触发价` |
| `CB_ImpliedVol` | 隐含波动率 | B-S反推或CB定价模型反推 |
| `CB_PremiumConvergence` | 溢价收敛速度 | 溢价率向0回归的速率 |
| `CB_ParityDelta` | 平价距离 | `转债价格 - 转股价值` |

#### 机构/基金 (5)
| 因子名 | 计算 | 伪代码 |
|--------|------|--------|
| `FundFlow_Quarterly` | 基金季度持仓变化 | 公募基金持仓变化率 |
| `FundConcentration` | 机构持仓集中度 | 持仓机构数的 HHI 指数 |
| `AnalystCoverage` | 分析师覆盖率 | 覆盖分析师人数变化 |
| `AnalystUpgrade` | 分析师评级上调 | (远期，需付费数据) |
| `SupplyChainSentiment` | 产业链舆情 | (远期NLP) |

#### 其他 (6)
| 因子名 | 计算 | 伪代码 |
|--------|------|--------|
| `CB_IssueDate` | 转债距发行天数 | `today - 发行日` |
| `CB_MaturityDate` | 转债距到期天数 | `到期日 - today` |
| `CB_RedemptionSignal` | 强赎触发标记 | `bool: 正股价 >= 强赎触发价 × N天` |
| `CB_Vega` | 转债波动率敏感度 | (远期) |
| `NewsCount` | 新闻公告数量 | 相关新闻/公告数量变化率 |

### 2.6 因子池汇总

| 类别 | 数量 | 服务门派 |
|------|------|----------|
| 量价 | 57 | 趋势/龙头/多因子/均值回归/轮动/小市值 |
| 基本面 | 36 | 多因子/小市值/轮动 |
| 情绪 | 25 | 龙头战法/事件驱动 |
| 事件 | 21 | 事件驱动 |
| 另类 | 28 | 资金流/可转债/多因子 |
| **合计** | **167** | |

---

## 3. 策略层 (9大门派)

### 3.1 趋势交易

**核心逻辑**: 价格沿趋势运行，买入上升趋势，趋势反转卖出。不预测顶底只跟随。

**选取因子** (18个):
```
量价: momentum_5d/10d/20d, MACD_hist, price_vs_ma20/60/120/250,
      LongMASlope, MultiTimeframeScore, ADX, AroonOscillator,
      MADisparity, UpDaysRatio, StreakCount, PricePosition,
      HullMA_Diff, KAMA_Diff, VolumeBreakout, CMO, ForceIndex
基本面: (可选过滤) RevenueGrowth_YoY, ProfitGrowth_YoY
```

**信号合成**:
```python
def composite_signal(factors: dict) -> float:
    # 每个因子截面 Z-score 标准化
    z_scores = {name: zscore(value) for name, value in factors.items()}
    # 等权合成
    score = sum(z_scores.values()) / len(z_scores)
    # 市场环境过滤
    if market_ma20_breadth < 0:  # 一半以上股票在MA20之下
        score = 0
    if ADX < 20:  # 无趋势环境
        score = 0
    return score
```

**调仓规则**:
- 频率: 周频 (周一开盘)
- Top-K: 10
- 止损: -10% 无条件
- 止盈: trailing stop 从最高点回撤 8%
- ADX < 20 或全市场 MA20 中位数 < 0 → 空仓

**关键风险**: 震荡市连续止损是主要亏损源。必须有市场环境过滤器。

---

### 3.2 龙头战法

**核心逻辑**: 只做全市场最强龙头。识别情绪周期+连板强度+辨识度，分歧转一致买入，情绪拐头/地位被替代卖出。

**选取因子** (22个):
```
量价: ConsecutiveLimitUp, LimitUpDetection, SealAmountRatio,
      FirstSealTime, OpenToSealRatio, VolRatio, LimitUpType
情绪: MarketSentiment, LimitUpRatio, BlastRate, YestLimitUpPremium,
      YestLimitUpClosePremium, UpgradeRate, HeightPeak,
      LeadStockConfirmScore, DragonHeadSwitch, EmotionCyclePhase,
      FakeBreakCount, InflowOutflowRatio, MarketMicroStructure,
      SeatConcentration, SeatNetFlow, InstitutionSeatRatio,
      FamousTraderSeatRatio
```

**信号合成 (状态机)** - 非简单打分:

```python
class DragonHeadStateMachine:
    # 情绪周期判定
    phase = detect_cycle_phase(upgrade_rate, blast_rate)
    
    if phase in ("退潮", "冰点"):
        return EMPTY  # 空仓
    
    # 选龙: 取全市场 LeadStockConfirmScore 最高的 2 只
    candidates = top_k_by_score(factor_matrix, "LeadStockConfirmScore", k=2)
    
    for c in candidates:
        # 入场条件: 分歧转一致
        if c.LimitUpType == "烂板" and c.T_1_Volume > 2.0:
            if next_day_gap(c) > 0.02 and next_day_FirstSealTime < 30:
                BUY(c, weight=0.25)
        
        # 出场条件
        if DragonHeadSwitch:  # 龙二 > 龙一
            SELL(symbol)
        if phase == "退潮":
            SELL_ALL()
        if VolRatio > 3 and daily_return < 0.02:
            SELL(symbol)
```

**调仓规则**:
- 频率: 事件触发 (日频扫描)
- 最大持仓: 2只
- 单只仓位: 20-30%
- 止损: -5% (龙头不回头)
- 涨跌停流动性风险: 板上买不到，盘中炸板可以撤买

**关键风险**: 信号稀疏(月均2-3次)，波动极大(日振幅15%+)，流动性风险。需极严格风控。

---

### 3.3 多因子选股

**核心逻辑**: 多因子给全市场打分，买得分最高的 N 只，定期换仓。追求长期稳定因子溢价。

**选取因子** (30个):
```
量价: momentum_5d/10d/20d, price_vs_ma60/120, VolRatio,
      TurnoverRate, AmihudIlliquidity, SectorRelativeStrength,
      RollingBeta, RollingSharpe, MaxDD_60d, IdiosyncraticVol,
      DownsideVolatility, PricePosition, Skewness_20d
基本面: PE_TTM, PE_PctRank, PB, PB_PctRank, PS_TTM, ROE_TTM,
        ROE_Stability, GrossMargin, NetProfitMargin, OCF_to_Profit,
        DebtRatio, RevenueGrowth_YoY, ProfitGrowth_YoY,
        EV_to_EBITDA, FCF_Yield, AssetTurnover, AccrualsRatio,
        EarningsYield, PEG, BookToPrice, DividendYield,
        RND_to_Revenue, QuickRatio, InterestCover
另类: NorthboundHoldingRatio, NorthboundCumFlow,
      AnalystCoverage, FundConcentration
```

**信号合成 (IC加权)**:
```python
def composite_signal(factors: dict) -> pd.Series:
    weights = {}
    for name in factors:
        # 过去12个月每个因子的 RankIC 均值
        weights[name] = factor_ic_history[name].tail(12).mean()
    
    # 归一化权重
    total = sum(abs(w) for w in weights.values())
    weights = {k: v/total for k,v in weights.items()}
    
    # 行业中性截面 Z-score
    for sector in sectors:
        mask = stocks_in_sector(sector)
        for name in factors:
            factors[name][mask] = zscore(factors[name][mask])
    
    # 合成
    score = sum(weights[n] * factors[n] for n in factors)
    return score
```

**调仓规则**:
- 频率: 月度
- Top-K: 30
- 行业偏离 ≤ 25%
- 剔除: ST, TurnoverRate<0.5%, Amihud>95分位
- 权重: 等权 或 IC加权

**关键风险**: 因子拥挤、因子衰减、风格轮动。需定期IC分析+风格暴露监控。

---

### 3.4 事件驱动

**核心逻辑**: 不是单一策略，而是一组独立子策略。靠事件的统计规律获得超额收益。

**子策略列表**:

#### 子策略1: 业绩超预期
```python
触发: EarningsSurprise > 0.2
买入: 公告次日，且 GapReturn < 5% (未一字板)
持有: 5-20 个交易日
卖出: 持有期满 or 累计收益 > 20% or -8% 止损
```

#### 子策略2: 高送转全流程
```python
阶段1: HDSPipelineStage=1 → 买入, 股东大会前卖出
阶段2: HDSPipelineStage=2 → 买入, 除权前3天卖出
阶段3: 除权日买入, 持有10天 or +15% 止盈 (填权)
```

#### 子策略3: ST摘帽
```python
触发: STRemovalProb > 0.7 and DelistingRisk=False
买入: 立即
卖出: 正式摘帽公告日 or 预期落空(STRisk持续)
```

#### 子策略4: 回购/增持
```python
触发: BuybackAnnounce and 回购金额/流通市值 > 0.5%
       or MajorSHIncrease and 增持比例 > 0.1%
买入: 公告次日
持有: 10 个交易日
```

#### 子策略5: 解禁事件 (反向/波动率)
```python
解禁前10日: 减仓/空仓
解禁后5日: 若无实质性砸盘，重新评估
```

**调仓规则**:
- 频率: 事件触发日
- 资金模式: 按强度排序分配 (总仓位 ≤ 50%)
- 单只仓位: 5-10%

**关键风险**: "利好出尽"效应; 事件数据频率低; 需事件日历系统。

---

### 3.5 均值回归

**核心逻辑**: 价格偏离均值后回归。在极值点逆向交易。

**选取因子** (15个):
```
量价: RSI_14, BBPosition, VWAP_Distance, PricePosition,
      RecentHigh_30d, GapReturn, IntradayReversal,
      DailyRange, StreakCount, IdiosyncraticVol,
      WPR, InsideDay, MADisparity, Skewness_20d,
      DownsideVolatility
```

**信号合成 (阈值触发 + 归一化)**:
```python
def composite_signal(factors: dict) -> float:
    signals = []
    
    # 超买超卖
    if RSI_14 < 30:      signals.append(+1)
    if RSI_14 > 70:      signals.append(-1)
    if WPR < -80:        signals.append(+1)
    if WPR > -20:        signals.append(-1)
    if BBPosition < 0.05: signals.append(+1)
    if BBPosition > 0.95: signals.append(-1)
    if VWAP_Distance < -0.02: signals.append(+1)
    if VWAP_Distance > 0.02:  signals.append(-1)
    
    # 开盘跳空回归
    if GapReturn < -0.03: signals.append(+1)
    if GapReturn > 0.03:  signals.append(-1)
    
    # 连涨连跌回归
    if StreakCount < -4:  signals.append(+1)
    if StreakCount > 4:   signals.append(-1)
    
    # 波动率均值回归 (vol回到中位才入场)
    if IdiosyncraticVol > historical_90th:
        return 0  # 等vol下来
    
    return sum(signals)
```

**调仓规则**:
- 频率: 日频
- 持仓: 5-10个
- 回归目标: MA20或布林中轨
- 止损: -5%
- 限制: 只做大中盘 (TurnoverRate > 2%)
- 趋势过滤: ADX > 30 时暂停

**关键风险**: 趋势来了做回归 = 接飞刀。必须有趋势环境过滤。

---

### 3.6 行业轮动

**核心逻辑**: A股结构性行情极强，选对行业比选对个股更重要。

**选取因子** (14个):
```
量价: SectorRelativeStrength, momentum_5d/10d/20d,
      VolRatio(板块), CumulativeReturn_5d,
      RollingSharpe(板块), MaxDD_60d(板块)
情绪: SectorHeat
另类: NorthboundNetBuy(板块), MarginBalanceChange(板块),
      FundFlow_Quarterly(板块), InflowOutflowRatio(板块)
```

**板块划分**: 申万一级31个行业 + 现有8个自定板块 ≈ 39个

**三层打分**:
```python
def composite_signal(blocks: List[Block]) -> dict:
    for block in blocks:
        momentum_score = (
            0.4 * zscore(block.momentum_5d) +
            0.3 * zscore(block.momentum_10d) +
            0.2 * zscore(block.momentum_20d) +
            0.1 * zscore(block.SectorRelativeStrength)
        )
        flow_score = (
            0.4 * zscore(block.InflowOutflowRatio) +
            0.3 * zscore(block.NorthboundNetBuy) +
            0.3 * zscore(block.MarginBalanceChange)
        )
        crowding_score = (  # 反向
            -0.5 * zscore(block.VolRatio) -
            0.5 * zscore(block.成交额占全市场比的分位数)
        )
        
        block.score = (
            0.6 * momentum_score +
            0.3 * flow_score +
            0.1 * crowding_score
        )
    
    return {b.name: b.score for b in blocks}
```

**日历增强**:
```
Q1(年报行情): 基本面层权重×1.5
Q3(中报行情): 基本面层权重×1.5
11月-4月: 小盘成长偏向
```

**调仓规则**:
- 频率: 周度
- Top-K: 3个板块
- 板块内选股: Top-5动量最强 or 板块ETF
- 止盈: 板块排名掉出前5
- 止损: 板块周跌幅 > 8%

**关键风险**: 板块热度过高后的杀跌。拥挤度过滤决定成败。

---

### 3.7 小市值策略

**核心逻辑**: A股最小市值股票长期存在超额收益。

**选取因子** (12个):
```
量价: FloatMV, TurnoverRate, AmihudIlliquidity,
      momentum_20d(反向), VolRatio
基本面: PE_PctRank, PB_PctRank, DebtRatio,
        NetProfitMargin, FCF_Yield, STRisk, DelistingRisk
事件: AOIP_Listing, MajorSHDecrease(负向)
```

**信号合成**:
```python
def composite_signal(df: pd.DataFrame) -> pd.Series:
    # 负面清单过滤
    df = df[~df.ST]
    df = df[~df.DelistingRisk]
    df = df[~df.MajorSHDecrease_recent]
    df = df[df.TurnoverRate > 0.005]  # 换手率 > 0.5%
    
    # 负向排名打分 (越小越好)
    score = (
        -0.50 * zscore(df.FloatMV) +        # 市值越小分越高
        -0.20 * zscore(df.PB_PctRank) +      # 越便宜分越高
        -0.15 * zscore(df.VolRatio) +        # 缩量好于放量
        -0.10 * zscore(df.PE_PctRank) +
        +0.05 * zscore(df.FCF_Yield)
    )
    return score
```

**调仓规则**:
- 频率: 月度
- Top-K: 30 (小市值必须充分分散)
- 等权
- 单只仓位 3-5%

**关键风险**: 注册制下壳价值下降; 财务造假踩雷; 流动性不足(个别日成交<500万)。

---

### 3.8 可转债策略

**核心逻辑**: A股可转债是独立资产类别——T+0、无涨跌停、债底保护、条款博弈丰富。

**选取因子** (16个，全来自另类因子中的转债专用):
```
CB_Price, CB_PremiumRate, CB_DoubleLowScore, CB_Delta, CB_YTM,
CB_DownwardTriggerDist, CB_Vega, CB_ImpliedVol,
CB_PremiumConvergence, CB_ParityDelta, CB_IssueDate,
CB_MaturityDate, CB_RedemptionSignal
正股: PE_TTM, PB, FloatMV, ROE_TTM, momentum_20d
```

**子策略**:

#### 子策略1: 双低策略 (主力)
```python
# 买入双低分最高的10只
low_score = percentile_rank(CB_Price) + percentile_rank(CB_PremiumRate)
top10 = argsort(low_score)[:10]
# 月度调仓
# 卖出: 价格>130 or 双低分掉出前20%
```

#### 子策略2: 折价套利
```python
if CB_ParityDelta < -0.02:  # 折价2%以上
    BUY_CONVERTIBLE(symbol)
    # 理想: 买入转债 + 转股 + 次日卖正股 (需融券)
    # 实际: 持有到折价收敛 or 转股期开放
```

#### 子策略3: 下修博弈
```python
if CB_DownwardTriggerDist < 0.05 and CB_YTM > 0.03:
    BUY(symbol)
    # 持有到下修公告 or 正股涨回
```

#### 子策略4: 新债抢权配售
```python
# 申购日前: 买入正股 → 申购日: 缴款 → 上市日: 卖出转债+正股
# 风险: 正股持有期间下跌吃掉转债溢价
```

#### 子策略5: Delta对冲 (远期)
```python
# 买入转债 + 做空 delta 份正股
# 收益: 波动率上升 + gamma收益
```

**T+0适配**:
```python
if instrument.type == "convertible_bond":
    can_sell_today = True
    has_price_limit = False
```

**关键风险**: 强赎风险(临近强赎价不碰); 到期流动性; 信用风险; 下修不一定发生。

---

### 3.9 资金流/聪明钱跟踪

**核心逻辑**: 跟踪大资金的进出痕迹，主要做日频/周频跟随。

**选取因子** (13个):
```
另类: NorthboundNetBuy, NorthboundCumFlow, NorthboundHoldingRatio,
      NorthboundHoldChangeRate, MarginBuyRatio, MarginBalanceChange,
      BlockTradeDiscount, BlockTradeAmount, FundFlow_Quarterly,
      FundConcentration
情绪: InflowOutflowRatio, SeatNetFlow, InstitutionSeatRatio
量价: VolRatio (确认过滤)
```

**信号合成 (5路资金加权)**:
```python
score = (
    0.30 * zscore(NorthboundCumFlow_5d) +    # 北向外资持续
    0.15 * zscore(MarginBalanceChange_3d) +   # 两融温和
    0.25 * zscore(InflowOutflowRatio_5d) +    # 主力大单
    0.15 * zscore(BlockTradeDiscount) +       # 大宗折价率
    0.15 * zscore(FundConcentration)          # 机构集中度
)
# 确认过滤
if VolRatio < 0.5:  # 缩量资金信号失真
    score *= 0.5
if VolRatio > 1.2:  # 放量确认
    score *= 1.2
```

**调仓规则**:
- 频率: 周度
- Top-K: 15
- 止损: -8%
- 止盈: 从最高点回撤 10%

**关键风险**:
- 北向短期进出 vs 持续加仓需要区分 (用 CumFlow_5d/20d)
- 两融要反向解读——高位融资暴涨 = 风险信号
- 公募持仓低频(季度)但有持续性，适合做底层锚

---

### 3.10 9大门派总览

| # | 门派 | 频率 | 信号类型 | 容量 | 因子数 | 难度 |
|---|------|------|----------|------|--------|------|
| 1 | 趋势交易 | 周 | 线性打分 | 大 | 18 | ⭐ |
| 2 | 龙头战法 | 事件/日 | 状态机+规则 | 小 | 22 | ⭐⭐⭐ |
| 3 | 多因子选股 | 月 | IC加权 | 大 | 30 | ⭐⭐ |
| 4 | 事件驱动 | 事件触发 | 子策略集合 | 中 | 16 | ⭐⭐ |
| 5 | 均值回归 | 日 | 阈值触发 | 中 | 15 | ⭐ |
| 6 | 行业轮动 | 周 | 多层打分 | 大 | 14 | ⭐ |
| 7 | 小市值 | 月 | 负向排名 | 小 | 12 | ⭐ |
| 8 | 可转债 | 月/事件 | 子策略集合 | 中 | 16 | ⭐⭐⭐ |
| 9 | 资金流 | 周 | 多源合成 | 中 | 13 | ⭐⭐ |

---

## 4. Backtest 引擎升级

### 4.1 现有能力保留

```
✅ 手续费/滑点
✅ T+1 规则
✅ 权益曲线/交易日志/指标(Sharpe/Calmar/MaxDD/WinRate/AnnualReturn)
✅ 自定义信号源(Top-K选股)
```

### 4.2 新增: 多频率 Scheduler

```python
class RebalanceSchedule(Enum):
    DAILY = "daily"
    WEEKLY = "weekly"
    MONTHLY = "monthly"
    EVENT = "event"

class BacktestScheduler:
    def check(self, date: datetime, strategy_id: str) -> bool:
        freq = self.strategy_freq[strategy_id]
        if freq == RebalanceSchedule.EVENT:
            # 检查信号矩阵中当日是否有非 NaN 值
            return self.signal_matrix.loc[date].notna().any()
        elif freq == RebalanceSchedule.DAILY:
            return True
        elif freq == RebalanceSchedule.WEEKLY:
            return date.weekday() == 0  # 周一
        elif freq == RebalanceSchedule.MONTHLY:
            return date.day == self.first_trading_day_of_month(date)
```

### 4.3 新增: 多策略并行

```python
class MultiStrategyBacktestRunner:
    def __init__(self, mode: str):
        self.mode = mode  # "independent" or "portfolio"
        self.accounts = {}
        self.strategies = {}
    
    def run(self, start, end):
        for date in trading_calendar:
            for sid, strategy in self.strategies.items():
                if self.scheduler.check(date, sid):
                    signals = strategy.composite(self.factor_matrix, date)
                    if self.mode == "independent":
                        self.execute_independent(sid, signals)
                    else:
                        aggregated = self.aggregate_all_signals()
                        self.execute_portfolio(aggregated)
```

### 4.4 新增: 事件驱动

信号格式从 dense → sparse:
```
# Dense (现有): 每天每个股票都有值
# Sparse (事件): 只有事件日有非 NaN
# 例如: 2024-03-15 的 "EarningsSurprise" 因子只对发布了公告的 30 只股票有值
```

### 4.5 性能: 因子预计算缓存

```python
class FactorCache:
    def __init__(self):
        self.matrix: pd.DataFrame = None  # MultiIndex(symbol, factor) × dates
    
    def precompute_all(self, symbols, start, end):
        """在回测前一次性计算所有因子"""
        raw = DataHub.load_daily(symbols, start, end)
        for factor in FactorRegistry.all():
            self.matrix[factor.name] = factor.compute(raw)
        self.matrix.to_parquet("factor_cache.parquet")
    
    def get_slice(self, date, symbols=None):
        """回测循环零计算，纯切片"""
        return self.matrix.loc[date]
```

---

## 5. Sim Trading 升级

### 5.1 多策略多账户

```python
class SimTradingManager:
    accounts: Dict[str, SimAccount]  # strategy_id → account
    
    def daily_loop(self):
        for sid, strategy in self.strategies.items():
            if self.scheduler.check(today, sid):
                signals = strategy.composite(self.live_factor_data)
                if self.mode == "independent":
                    self.accounts[sid].execute(signals)
                else:
                    aggregated = self.aggregate_all()
                    self.master_account.execute(aggregated)
```

### 5.2 组合模式

```python
class PortfolioSignalAggregator:
    def aggregate(self, all_strategy_signals: dict) -> pd.Series:
        """跨策略竞争: 所有信号统一 Z-score → Top-N"""
        combined = pd.concat(all_strategy_signals.values())
        combined_z = zscore(combined)
        return combined_z.nlargest(self.top_n)
```

### 5.3 可转债 T+0

```python
if instrument.type == "convertible_bond":
    allow_sell_today = True
    allow_buy_at_limitup = True
else:
    allow_sell_today = False
    allow_buy_at_limitup = False
```

---

## 6. 数据层

### 6.1 统一接口

```python
class DataProvider(ABC):
    def get_data(self, start, end, symbols, fields) -> pd.DataFrame: ...

class BarDataProvider(DataProvider): ...       # 日线 OHLCV
class FundamentalProvider(DataProvider): ...   # 财报
class EventDataProvider(DataProvider): ...     # 公告/高送转/ST/解禁
class FlowDataProvider(DataProvider): ...      # 北向/两融/大宗
class CBDataProvider(DataProvider): ...        # 可转债
class SentimentProvider(DataProvider): ...     # 情绪/龙虎榜/NLP
```

### 6.2 数据源映射

| 数据需求 | 当前状态 | 理想源 | 优先级 |
|----------|----------|--------|--------|
| 日线 OHLCV | ✅ BaoStock | 保持 | P0 |
| 基本面(财务) | ⚠️ 不完整 | Tushare Pro / Wind | P0 |
| 涨停/连板/封单 | ❌ | 东方财富 / Tushare | P0 |
| 龙虎榜 | ❌ | 东方财富 | P0 |
| 北向资金 | ❌ | Tushare / Wind | P1 |
| 两融数据 | ❌ | Tushare / Wind | P1 |
| 大宗交易 | ❌ | 东方财富 / Tushare | P1 |
| 可转债 | ❌ | 集思录 / Tushare | P1 |
| 指数成分股调仓 | ❌ | 中证指数公司 | P2 |
| 高管增减持 | ❌ | Tushare / 巨潮 | P2 |
| 分析师一致预期 | ❌ | Wind / 东方财富 | P2 |
| 高送转公告 | ❌ | 东方财富 / Tushare | P2 |
| 回购/股权激励 | ❌ | 东方财富 / Tushare | P2 |
| NLP 舆情 | ❌ | 自建 / 外部API | P3 |
| Tick/L2 盘口 | ❌ | vnpy → CTP/XTP | P3 |

---

## 7. 风控

### 7.1 现有规则保留
```
MaxPositionPct:    单只 ≤ 8%
MaxDrawdown:       账户 ≤ -20%
DailyLossLimit:    每日 ≤ -5%
```

### 7.2 新增策略层面

```
MaxStrategyExposure:    龙头战法 ≤ 30%总仓位
MaxTurnover:            日换手限制
MaxSectorExposure:      单行业 ≤ 25% (组合模式)
```

### 7.3 硬性否决 (所有策略通用)

```
EXCLUDE_ST:         ST/*ST 禁止买入
EXCLUDE_DELIST:     退市风险 禁止买入
EXCLUDE_LOW_LIQ:    TurnoverRate<0.5% or Amihud>95分位 禁止买入
EXCLUDE_SUSPENDED:  停牌跳过
EXCLUDE_LIMIT:      涨停不买, 跌停不卖
EXCLUDE_IPO_60D:    上市不足60天不参与
```

### 7.4 动态止损升级

```
现有: -8% 止损 ✅ 保留
新增: TrailingStop_ATR = 从最高点回撤 2×ATR
新增: TimeStop = 持仓N天无正收益 → 离场
```

---

## 8. 实施优先级

| 阶段 | 内容 | 依赖 |
|------|------|------|
| Phase 0 | 数据源扩展 (东方财富/Tushare Pro) | - |
| Phase 1 | 因子池补齐 (量价+基本面) + 趋势交易完善 | Phase 0 |
| Phase 2 | 多因子选股 + 行业轮动 + 小市值 | Phase 1 |
| Phase 3 | 均值回归 + 资金流 | Phase 1 |
| Phase 4 | 事件驱动 + 龙头战法 | Phase 0 (高送转/龙虎榜数据) |
| Phase 5 | 可转债 | Phase 0 (集思录/Tushare) |
| Phase 6 | backtest引擎多频率+多策略升级 | Phase 1 |
| Phase 7 | sim_trading多策略多账户 | Phase 6 |

---

## 附录A: 与现有 `2026-06-02-factor-platform-upgrade-design.md` 的关系

该spec覆盖因子升级(100+因子→本spec扩展至168)、数据清洗、组合搜索、校验系统。
本spec覆盖多策略平台设计(9大门派)、backtest/sim trading引擎升级、数据层架构。
两文档互补，因子+策略 构成完整量化平台。
