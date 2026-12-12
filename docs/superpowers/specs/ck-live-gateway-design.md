# ck-live gateway design (R-19)

> **Status:** design only — no implementation in v1.x.  
> **Phase:** 3 (after sim reconciliation + portfolio risk are stable).

## Goal

Provide a broker-agnostic **order gateway** so `ck-sim` paper trading rules can later attach to real OMS/broker APIs without importing research or web layers.

## Boundaries

| Layer | Responsibility | Must NOT |
|-------|----------------|----------|
| `ck-live` | Order routing, broker session, fill callbacks | Import `ck-research`, `ck-web` |
| `ck-sim` | Paper fills, scoring, account state | Talk to broker directly |
| `ck-validate` | Post-trade / reconciliation audits | Submit orders |
| `ck-web` | Read-only status + manual triggers | Hold broker credentials |

## Gateway abstraction

```python
class LiveGateway(Protocol):
    def connect(self) -> None: ...
    def submit_order(self, order: OrderRequest) -> str: ...
    def cancel_order(self, broker_order_id: str) -> bool: ...
    def poll_fills(self) -> list[FillEvent]: ...
```

Implementations (future):

- `PaperGateway` — delegates to existing `ck-sim` (Phase 2 bridge)
- `VnpyGateway` — vn.py adapter (Phase 3, optional)
- `ManualGateway` — CSV / webhook for semi-auto workflows

## vn.py Phase 3 scope

1. **In scope:** CTP/IB stub adapter interface, session lifecycle, idempotent order IDs.  
2. **Out of scope:** Strategy research, factor compute, web UI trading buttons without audit gate.  
3. **Promotion path:** sim account → `promotions.json` PASS audit → live account profile references same `execution_rules_hash`.

## Config layout (planned)

```
config/live/
  defaults.yaml
  accounts/
    trend_live.yaml   # broker_id, gateway, risk_profile
```

Secrets (`BROKER_TOKEN`, etc.) via environment only.

## Safety gates

1. `ck-validate` audit PASS for promoted combo.  
2. `ck-portfolio` RiskManager pre-check on every order.  
3. Daily loss / drawdown circuit breaker halts gateway.  
4. All live orders logged to `${SSD}/logs/live/` with immutable sequence numbers.

## Migration from sim

| Sim artifact | Live equivalent |
|--------------|-----------------|
| `runtime/sim/{id}/account.json` | `runtime/live/{id}/account.json` |
| `runtime/scores/{id}.parquet` | unchanged — scoring stays offline |
| Tencent quotes | Broker L1/L2 or approved vendor feed |

## Non-goals (v1)

- HFT / sub-second co-location  
- Cross-border multi-broker netting  
- Embedded strategy execution inside gateway process  

## Next steps (when implementing)

1. Spec review with broker choice (vn.py vs native SDK).  
2. Add `packages/ck-live` stub + contract tests (no network).  
3. Wire `PaperGateway` first; live broker second.
