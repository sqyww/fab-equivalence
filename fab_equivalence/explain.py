"""Model-backed explanation layer for FabGate.

The equivalence verdict is produced by deterministic geometry and is never
delegated to a model. This module only consumes an already-computed report,
builds one canonical structured task, and asks an OpenAI-compatible chat
endpoint to turn the difference clusters into Chinese repair guidance.

Design rules:

- Same task, same prompt: every provider receives byte-identical messages; the
  prompt SHA-256 is recorded so runs are comparable.
- Credentials come from environment variables only. Reports never contain a
  key; a missing key is recorded as ``skipped_no_credentials``, never faked.
- Only the standard library is used (``urllib.request``), and the transport is
  injectable so tests run without network access.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import time
from typing import Callable
import urllib.error
import urllib.request

VERDICT_SOURCE = "deterministic_geometry"

_SYSTEM_PROMPT = """你是 FabGate 发板闸的解释层，任务是把「生产包与工程不等价」的结构化差异翻译成中文排查建议。

硬性约束：
1. 等价结论由确定性几何算法给出，已经固定。你不得质疑、不得重新判定，也不得输出替代的等价/不等价结论。
2. 只根据输入的结构化差异书写：按簇给出根因假设与 2–4 条可执行核对步骤，引用具体位号脚号、差异数量与坐标范围。
3. 不编造输入中没有的位号、网络名或层名；信息不足时明确写出需要补充哪项检查。
4. 输出 Markdown，每簇一个小节，标题含簇编号与类型；总长不超过 700 字。"""


@dataclass(frozen=True)
class ProviderSpec:
    name: str
    env_key: str
    base_url: str
    model: str
    base_url_env: str
    model_env: str

    def to_dict(self) -> dict:
        return {
            "provider": self.name,
            "env_key": self.env_key,
            "base_url": self.base_url,
            "default_model": self.model,
        }


PROVIDERS: dict[str, ProviderSpec] = {
    "deepseek": ProviderSpec(
        name="deepseek",
        env_key="DEEPSEEK_API_KEY",
        base_url="https://api.deepseek.com/v1",
        model="deepseek-flash",
        base_url_env="FABGATE_DEEPSEEK_BASE_URL",
        model_env="FABGATE_DEEPSEEK_MODEL",
    ),
    "minimax": ProviderSpec(
        name="minimax",
        env_key="MINIMAX_API_KEY",
        base_url="https://api.minimax.cn/v1",
        model="MiniMax-M4",
        base_url_env="FABGATE_MINIMAX_BASE_URL",
        model_env="FABGATE_MINIMAX_MODEL",
    ),
    "openai": ProviderSpec(
        name="openai",
        env_key="OPENAI_API_KEY",
        base_url="https://api.openai.com/v1",
        model="gpt-4.1-mini",
        base_url_env="FABGATE_OPENAI_BASE_URL",
        model_env="FABGATE_OPENAI_MODEL",
    ),
}


DEFAULT_MAX_TOKENS = 4096


def resolve_provider(name: str, env: dict[str, str] | None = None, model: str | None = None) -> dict:
    """Return the effective config for one provider; ``--model`` wins over env."""
    if name not in PROVIDERS:
        raise KeyError(f"unknown provider: {name}")
    spec = PROVIDERS[name]
    env = os.environ if env is None else env
    raw_max = (env.get("FABGATE_MAX_TOKENS") or "").strip()
    try:
        max_tokens = int(raw_max) if raw_max else DEFAULT_MAX_TOKENS
    except ValueError:
        max_tokens = DEFAULT_MAX_TOKENS
    if max_tokens <= 0:
        max_tokens = DEFAULT_MAX_TOKENS
    return {
        "provider": spec.name,
        "api_key_env": spec.env_key,
        "base_url": (env.get(spec.base_url_env) or spec.base_url).rstrip("/"),
        "model": model or env.get(spec.model_env) or spec.model,
        "max_tokens": max_tokens,
        "reasoning_effort": (env.get("FABGATE_REASONING_EFFORT") or "").strip() or None,
    }


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _cluster_rows(report: dict, localization: dict | None) -> list[dict]:
    source = None
    if localization and localization.get("clusters"):
        source = localization
    elif (report.get("localization") or {}).get("clusters"):
        source = report["localization"]
    if source is not None:
        rows: list[dict] = []
        for cluster in source["clusters"]:
            row = {
                "cluster": cluster.get("key") or cluster.get("cluster"),
                "kind": cluster.get("kind", ""),
                "group": cluster.get("group", ""),
                "difference_count": cluster.get("difference_count", 0),
                "pin_count": cluster.get("pin_count", 0),
                "pins": [],
                "suggestion": cluster.get("suggestion", ""),
            }
            if cluster.get("bbox_mm"):
                row["bbox_mm"] = cluster["bbox_mm"]
            pins: list[str] = []
            for pin in (cluster.get("pins") or [])[:8]:
                key = pin.get("pin") if isinstance(pin, dict) else pin
                if key:
                    pins.append(str(key))
            row["pins"] = pins
            rows.append(row)
        return rows

    # No cluster list supplied: degrade to a per-type summary of the raw list.
    counts: dict[str, int] = {}
    for diff in report.get("differences") or []:
        kind = str(diff.get("type", "unknown"))
        counts[kind] = counts.get(kind, 0) + 1
    return [
        {
            "cluster": f"T{index:02d}",
            "kind": kind,
            "group": "",
            "difference_count": count,
            "pin_count": 0,
            "pins": [],
            "suggestion": "未提供簇清单，仅按差异类型汇总；可先运行 fabgate localize 获取根因簇。",
        }
        for index, (kind, count) in enumerate(sorted(counts.items()))
    ]


def build_task(
    report: dict,
    sample: str = "",
    report_sha256: str = "",
    localization: dict | None = None,
    max_clusters: int = 16,
) -> dict:
    """Canonical structured task shared by every provider."""
    summary = report.get("summary") or {}
    truth = report.get("truth") or {}
    rebuild = report.get("rebuild") or {}
    clusters = _cluster_rows(report, localization)
    shown = clusters[:max_clusters]
    return {
        "task": "explain_fabrication_package_differences",
        "sample": {
            "report": sample,
            "report_sha256": report_sha256,
            "equivalent": bool(summary.get("equivalent", False)),
            "difference_count": int(summary.get("difference_count", len(report.get("differences") or []))),
            "precision": summary.get("precision"),
            "recall": summary.get("recall"),
            "note": "Verdict is final and was computed by deterministic geometry.",
        },
        "board": {
            "pin_count": truth.get("pin_count"),
            "net_count": truth.get("net_count"),
            "same_net_pair_count": truth.get("same_net_pair_count"),
            "mapped_pin_count": rebuild.get("mapped_pin_count"),
            "copper_islands_without_pins": rebuild.get("copper_islands_without_pins"),
        },
        "clusters_meta": {
            "total": len(clusters),
            "shown": len(shown),
            "note": "pins list is truncated to 8 per cluster" if any(len(c.get("pins", [])) >= 8 for c in shown) else "",
        },
        "clusters": shown,
    }


def build_prompt(task: dict) -> dict:
    """Return messages plus a stable prompt hash; identical for every provider."""
    user_content = json.dumps(task, ensure_ascii=False, sort_keys=True, indent=2)
    messages = [
        {"role": "system", "content": _SYSTEM_PROMPT},
        {"role": "user", "content": user_content},
    ]
    canonical = json.dumps(messages, ensure_ascii=False, sort_keys=True)
    return {
        "messages": messages,
        "prompt_sha256": _sha256_text(canonical),
        "prompt_chars": len(canonical),
    }


def _default_transport(request: dict) -> dict:
    """Minimal HTTP transport over urllib (POST/GET JSON)."""
    data = None
    headers = dict(request.get("headers") or {})
    if request.get("body") is not None:
        data = json.dumps(request["body"]).encode("utf-8")
        headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(
        request["url"], data=data, headers=headers, method=request.get("method", "POST")
    )
    try:
        with urllib.request.urlopen(req, timeout=request.get("timeout", 60)) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            parsed = json.loads(raw) if raw.strip() else None
            return {"status": resp.status, "json": parsed, "text": raw, "error": None}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
        parsed = None
        try:
            parsed = json.loads(raw) if raw.strip() else None
        except json.JSONDecodeError:
            parsed = None
        return {"status": exc.code, "json": parsed, "text": raw, "error": None}
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        return {"status": 0, "json": None, "text": "", "error": f"{type(exc).__name__}: {exc}"}


def _headers(api_key: str) -> dict:
    return {"Authorization": f"Bearer {api_key}", "Accept": "application/json"}


def call_chat(
    config: dict,
    api_key: str,
    messages: list[dict],
    timeout: float = 120.0,
    transport: Callable[[dict], dict] | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> dict:
    transport = transport or _default_transport
    url = config["base_url"].rstrip("/") + "/chat/completions"
    body = {
        "model": config["model"],
        "messages": messages,
        "temperature": 0.2,
        "max_tokens": config.get("max_tokens", DEFAULT_MAX_TOKENS),
        "stream": False,
    }
    if config.get("reasoning_effort"):
        body["reasoning"] = {"effort": config["reasoning_effort"]}
    request = {
        "method": "POST",
        "url": url,
        "headers": _headers(api_key),
        "body": body,
        "timeout": timeout,
    }
    start = clock()
    raw = transport(request)
    elapsed_ms = int(round((clock() - start) * 1000))
    entry = {
        "provider": config["provider"],
        "model": config["model"],
        "max_tokens": config.get("max_tokens", DEFAULT_MAX_TOKENS),
        "reasoning_effort": config.get("reasoning_effort"),
        "base_url": config["base_url"],
        "api_key_env": config["api_key_env"],
        "prompt_sha256": _sha256_text(
            json.dumps(messages, ensure_ascii=False, sort_keys=True)
        ),
        "elapsed_ms": elapsed_ms,
        "http_status": raw.get("status"),
        "usage": None,
        "model_returned": None,
        "response": None,
        "response_chars": 0,
        "error": raw.get("error"),
        "status": "error",
    }
    if entry["error"]:
        return entry
    if raw.get("status") != 200:
        text = (raw.get("text") or "")[:300]
        entry["error"] = f"HTTP {raw.get('status')}: {text}".strip()
        return entry
    payload = raw.get("json") or {}
    try:
        choice = payload["choices"][0]
        content = (choice.get("message") or {}).get("content") or ""
        if not content and (choice.get("message") or {}).get("reasoning_content"):
            content = choice["message"]["reasoning_content"]
    except (KeyError, IndexError, TypeError):
        entry["error"] = "malformed response: missing choices[0].message.content"
        return entry
    if not content.strip():
        entry["error"] = "empty response content"
        return entry
    entry["status"] = "ok"
    entry["response"] = content.strip()
    entry["response_chars"] = len(entry["response"])
    entry["usage"] = payload.get("usage")
    entry["model_returned"] = payload.get("model")
    return entry


def list_models(
    config: dict,
    api_key: str,
    timeout: float = 30.0,
    transport: Callable[[dict], dict] | None = None,
) -> dict:
    """Discover model ids exposed by an OpenAI-compatible endpoint."""
    transport = transport or _default_transport
    raw = transport(
        {
            "method": "GET",
            "url": config["base_url"].rstrip("/") + "/models",
            "headers": _headers(api_key),
            "body": None,
            "timeout": timeout,
        }
    )
    if raw.get("error") or raw.get("status") != 200:
        return {
            "provider": config["provider"],
            "ok": False,
            "error": raw.get("error") or f"HTTP {raw.get('status')}",
            "models": [],
        }
    data = (raw.get("json") or {}).get("data") or []
    ids = sorted(
        str(item.get("id")) for item in data if isinstance(item, dict) and item.get("id")
    )
    return {"provider": config["provider"], "ok": True, "error": None, "models": ids}


def explain_report(
    report: dict,
    sample: str = "",
    report_sha256: str = "",
    providers: list[str] | None = None,
    models: dict[str, str] | None = None,
    localization: dict | None = None,
    env: dict[str, str] | None = None,
    transport: Callable[[dict], dict] | None = None,
    timeout: float = 120.0,
    clock: Callable[[], float] = time.monotonic,
    max_clusters: int = 16,
) -> dict:
    """Run the explanation layer for each requested provider.

    Providers without a key are recorded as ``skipped_no_credentials`` so a
    partial run is never presented as a full one.
    """
    env = os.environ if env is None else env
    names = providers or list(PROVIDERS)
    models = models or {}
    task = build_task(
        report,
        sample=sample,
        report_sha256=report_sha256,
        localization=localization,
        max_clusters=max_clusters,
    )
    prompt = build_prompt(task)
    entries: list[dict] = []
    for name in names:
        config = resolve_provider(name, env=env, model=models.get(name))
        api_key = (env.get(config["api_key_env"]) or "").strip()
        if not api_key:
            entries.append(
                {
                    "provider": name,
                    "model": config["model"],
                    "max_tokens": config.get("max_tokens", DEFAULT_MAX_TOKENS),
                    "reasoning_effort": config.get("reasoning_effort"),
                    "base_url": config["base_url"],
                    "api_key_env": config["api_key_env"],
                    "prompt_sha256": prompt["prompt_sha256"],
                    "status": "skipped_no_credentials",
                    "http_status": None,
                    "elapsed_ms": 0,
                    "usage": None,
                    "model_returned": None,
                    "response": None,
                    "response_chars": 0,
                    "error": f"{config['api_key_env']} is not set",
                }
            )
            continue
        entries.append(
            call_chat(config, api_key, prompt["messages"], timeout=timeout, transport=transport, clock=clock)
        )
    counts = {
        "requested": len(entries),
        "ok": sum(1 for e in entries if e["status"] == "ok"),
        "skipped_no_credentials": sum(
            1 for e in entries if e["status"] == "skipped_no_credentials"
        ),
        "failed": sum(1 for e in entries if e["status"] == "error"),
    }
    return {
        "contract": {
            "verdict_source": VERDICT_SOURCE,
            "model_participates_in_verdict": False,
            "note": (
                "The equivalence verdict is computed by deterministic geometry. "
                "Model output is advisory repair guidance only."
            ),
        },
        "task": {
            "sample": sample,
            "report_sha256": report_sha256,
            "equivalent": task["sample"]["equivalent"],
            "difference_count": task["sample"]["difference_count"],
            "cluster_count": task["clusters_meta"]["total"],
            "clusters_shown": task["clusters_meta"]["shown"],
            "prompt_sha256": prompt["prompt_sha256"],
            "prompt_chars": prompt["prompt_chars"],
            "system_prompt": _SYSTEM_PROMPT,
        },
        "providers": entries,
        "summary": counts,
    }


def dumps_report(report: dict) -> str:
    return json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
