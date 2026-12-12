"""DeepSeek LLM advisor — port of quant-engine DeepSeekExplorer advise path."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from ck_contracts.config_loader import load_yaml
from loguru import logger

from ck_research.factors.base import get_factor, list_factors_for_lane
from ck_research.lane import project_root

_LLM_KEY_HELP = (
    "Set DEEPSEEK_API_KEY in repo root .env. "
    "Get a key at https://platform.deepseek.com/api_keys"
)

ADVISE_SYSTEM_PROMPT = """You are a quantitative investment researcher specializing in Chinese A-share markets.

You are given backtest metrics and diagnostics for a factor combination. Suggest improvements:
- weight_notes: per-factor weight suggestions (increase/reduce/hold) with reasons
- add_factors: new factors from the provided lane pool (not already in the combo)
- avoid_patterns: short text warnings about factor combinations or regimes to avoid

Rules:
- Only reference factor names from the provided factor_pool for add_factors.
- Do not suggest factors already present in the combo unless discussing weights.
- Output ONLY valid JSON matching this schema (arrays of objects, not strings):
{
  "weight_notes": [{"factor": "adx_14", "suggestion": "reduce", "reason": "weak IS Sharpe"}],
  "add_factors": [{"factor": "rsi_14", "rationale": "confirm momentum", "priority": 1}],
  "avoid_patterns": ["short warning text"]
}
- suggestion must be one of: increase, reduce, hold.
"""

EMPTY_ADVISE: dict[str, list] = {
    "weight_notes": [],
    "add_factors": [],
    "avoid_patterns": [],
}


class LLMUnavailableError(RuntimeError):
    """DeepSeek LLM unavailable (missing key, network, or invalid response)."""


def _normalize_provider(raw: Any) -> str:
    if raw is False or raw is None:
        return "off"
    value = str(raw).strip().lower()
    if value in ("off", "false", "none", ""):
        return "off"
    return value


def load_llm_config(*, config_root: Path | None = None) -> dict[str, Any]:
    root = config_root or project_root()
    path = root / "config" / "research" / "llm.yaml"
    if not path.exists():
        return {"provider": "off"}
    cfg = load_yaml(path)
    cfg["provider"] = _normalize_provider(cfg.get("provider", "off"))
    return cfg


def _sanitize_add_factors(
    items: list[Any],
    lane_id: str,
    existing_factors: set[str],
) -> list[dict[str, Any]]:
    valid_pool = set(list_factors_for_lane(lane_id))
    sanitized: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        factor = str(item.get("factor", "")).strip()
        if not factor or factor in existing_factors:
            continue
        if factor not in valid_pool or get_factor(factor) is None:
            continue
        entry: dict[str, Any] = {
            "factor": factor,
            "rationale": str(item.get("rationale", "")),
        }
        priority = item.get("priority")
        if priority is not None:
            try:
                entry["priority"] = int(priority)
            except (TypeError, ValueError):
                pass
        sanitized.append(entry)
    return sanitized


def _sanitize_weight_notes(
    items: list[Any],
    existing_factors: set[str],
) -> list[dict[str, str]]:
    sanitized: list[dict[str, str]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        factor = str(item.get("factor", "")).strip()
        if not factor or factor not in existing_factors:
            continue
        suggestion = str(item.get("suggestion", "hold")).strip().lower()
        if suggestion not in ("increase", "reduce", "hold"):
            suggestion = "hold"
        sanitized.append({
            "factor": factor,
            "suggestion": suggestion,
            "reason": str(item.get("reason", "")),
        })
    return sanitized


def _sanitize_avoid_patterns(items: Any) -> list[str]:
    if not isinstance(items, list):
        return []
    return [str(x) for x in items if x]


def _match_factor_in_text(text: str, candidates: set[str]) -> str | None:
    for factor in sorted(candidates, key=len, reverse=True):
        if factor in text:
            return factor
    return None


def _coerce_weight_note(item: Any, existing_factors: set[str]) -> dict[str, str] | None:
    if isinstance(item, dict):
        return item
    if not isinstance(item, str) or not item.strip():
        return None
    text = item.strip()
    suggestion = "hold"
    for word in ("increase", "reduce", "hold"):
        if text.lower().startswith(word):
            suggestion = word
            text = text[len(word) :].strip()
            break
    factor = _match_factor_in_text(text, existing_factors)
    if not factor:
        return None
    reason = text
    if ":" in text:
        _, reason = text.split(":", 1)
    else:
        reason = text.replace(factor, "", 1).strip(" ,:-")
    return {"factor": factor, "suggestion": suggestion, "reason": reason.strip()}


def _coerce_add_factor(item: Any) -> dict[str, Any] | None:
    if isinstance(item, dict):
        return item
    if not isinstance(item, str) or not item.strip():
        return None
    text = item.strip()
    if ":" in text:
        factor, rationale = text.split(":", 1)
        return {"factor": factor.strip(), "rationale": rationale.strip()}
    if " " in text:
        factor, rationale = text.split(" ", 1)
        return {"factor": factor.strip(), "rationale": rationale.strip()}
    return {"factor": text, "rationale": ""}


def _normalize_advise_raw(
    raw: dict[str, Any],
    *,
    lane_id: str,
    existing_factors: set[str],
) -> dict[str, Any]:
    pool = set(list_factors_for_lane(lane_id))
    weight_notes = [
        note
        for item in raw.get("weight_notes") or []
        if (note := _coerce_weight_note(item, existing_factors))
    ]
    add_factors = [
        entry
        for item in raw.get("add_factors") or []
        if (entry := _coerce_add_factor(item))
        and str(entry.get("factor", "")).strip() in pool
        and str(entry.get("factor", "")).strip() not in existing_factors
    ]
    return {
        "weight_notes": weight_notes,
        "add_factors": add_factors,
        "avoid_patterns": raw.get("avoid_patterns") or [],
    }


class DeepSeekAdvisor:
    def __init__(
        self,
        api_key: str | None = None,
        base_url: str = "https://api.deepseek.com",
        model: str = "deepseek-chat",
        max_retries: int = 3,
    ) -> None:
        self.api_key = api_key or os.environ.get("DEEPSEEK_API_KEY", "")
        self.base_url = base_url
        self.model = model
        self.max_retries = max_retries

    @classmethod
    def from_config(cls, config: dict[str, Any] | None = None) -> DeepSeekAdvisor:
        cfg = config or load_llm_config()
        ds = cfg.get("deepseek") or {}
        return cls(
            base_url=str(ds.get("base_url", "https://api.deepseek.com")),
            model=str(ds.get("model", "deepseek-chat")),
            max_retries=int(ds.get("max_retries", 3)),
        )

    def ensure_available(self) -> None:
        if not self.api_key:
            raise LLMUnavailableError(
                f"DeepSeek API key not configured. {_LLM_KEY_HELP}"
            )

    def _get_client(self):
        from openai import OpenAI

        return OpenAI(base_url=self.base_url, api_key=self.api_key)

    def _call_llm(self, user_prompt: str, *, context: str) -> dict[str, Any]:
        self.ensure_available()
        last_error: Exception | None = None
        for attempt in range(self.max_retries):
            try:
                client = self._get_client()
                response = client.chat.completions.create(
                    model=self.model,
                    messages=[
                        {"role": "system", "content": ADVISE_SYSTEM_PROMPT},
                        {"role": "user", "content": user_prompt},
                    ],
                    response_format={"type": "json_object"},
                    temperature=0.7,
                )
                content = response.choices[0].message.content
                return json.loads(content or "{}")
            except json.JSONDecodeError as exc:
                last_error = exc
                logger.warning(f"JSON parse failed (attempt {attempt + 1})")
            except LLMUnavailableError:
                raise
            except Exception as exc:
                last_error = exc
                logger.warning(f"LLM call failed (attempt {attempt + 1}): {exc}")
                if attempt < self.max_retries - 1:
                    time.sleep(2**attempt)
        detail = str(last_error) if last_error else "unknown error"
        raise LLMUnavailableError(
            f"DeepSeek LLM unavailable ({context}, tried {self.max_retries} times): "
            f"{detail}. {_LLM_KEY_HELP}"
        )

    def _build_user_prompt(self, combo_context: dict[str, Any]) -> str:
        return json.dumps(combo_context, ensure_ascii=False, indent=2)

    def advise(self, combo_context: dict[str, Any]) -> dict[str, Any]:
        """Return structured advise per spec §6.4."""
        lane_id = str(combo_context.get("lane_id", "trend"))
        factors = combo_context.get("factors") or []
        existing = set(str(f) for f in factors)

        raw = self._call_llm(
            self._build_user_prompt(combo_context),
            context=f"advise lane={lane_id} combo={combo_context.get('combo_id')}",
        )
        normalized = _normalize_advise_raw(
            raw,
            lane_id=lane_id,
            existing_factors=existing,
        )
        return {
            "weight_notes": _sanitize_weight_notes(
                normalized.get("weight_notes") or [],
                existing,
            ),
            "add_factors": _sanitize_add_factors(
                normalized.get("add_factors") or [],
                lane_id,
                existing,
            ),
            "avoid_patterns": _sanitize_avoid_patterns(normalized.get("avoid_patterns")),
        }
