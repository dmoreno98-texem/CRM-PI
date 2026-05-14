"""
Claude API wrapper. Stateless utility used by every agent.

Public API
----------
generate(system_prompt, user_message, model="claude-sonnet-4-5") -> str
generate_json(system_prompt, user_message, model="claude-sonnet-4-5") -> dict | list
generate_batch(system_prompt, items, template_fn, batch_size=5) -> list

All calls:
  - load ANTHROPIC_API_KEY from the project-root .env on first use
  - retry up to 3 attempts with exponential backoff on any error
  - print per-call token usage and a running session total for cost tracking
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any, Callable, Sequence

from dotenv import load_dotenv
from anthropic import Anthropic

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

DEFAULT_MODEL = "claude-sonnet-4-5"
DEFAULT_MAX_TOKENS = 4000
MAX_ATTEMPTS = 3
BASE_BACKOFF_SECONDS = 2.0

_API_KEY = (os.getenv("ANTHROPIC_API_KEY") or "").strip()
_client: Anthropic | None = None

# ---------------------------------------------------------------------------
# Session-level token accounting
# ---------------------------------------------------------------------------

_session = {"input_tokens": 0, "output_tokens": 0, "calls": 0}


def reset_session_totals() -> None:
    _session["input_tokens"] = 0
    _session["output_tokens"] = 0
    _session["calls"] = 0


def session_totals() -> dict:
    return dict(_session)


def _record_usage(usage, label: str) -> None:
    inp = getattr(usage, "input_tokens", 0) or 0
    out = getattr(usage, "output_tokens", 0) or 0
    _session["input_tokens"] += inp
    _session["output_tokens"] += out
    _session["calls"] += 1
    print(
        f"    [llm:{label}] tokens in={inp} out={out} | "
        f"session in={_session['input_tokens']} out={_session['output_tokens']} calls={_session['calls']}"
    )


# ---------------------------------------------------------------------------
# Client lazy init
# ---------------------------------------------------------------------------


def _get_client() -> Anthropic:
    global _client
    if _client is None:
        if not _API_KEY:
            raise RuntimeError("ANTHROPIC_API_KEY missing in .env")
        _client = Anthropic(api_key=_API_KEY)
    return _client


# ---------------------------------------------------------------------------
# Core call with retry
# ---------------------------------------------------------------------------


def _call(
    system_prompt: str,
    user_message: str,
    model: str,
    max_tokens: int,
    temperature: float,
    label: str,
) -> str:
    client = _get_client()
    last: Exception | None = None
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            resp = client.messages.create(
                model=model,
                max_tokens=max_tokens,
                temperature=temperature,
                system=system_prompt,
                messages=[{"role": "user", "content": user_message}],
            )
            _record_usage(resp.usage, label)
            return "".join(b.text for b in resp.content if hasattr(b, "text"))
        except Exception as e:
            last = e
            if attempt < MAX_ATTEMPTS:
                wait = BASE_BACKOFF_SECONDS ** attempt
                print(
                    f"    [llm:{label}] attempt {attempt} failed "
                    f"({type(e).__name__}: {str(e)[:160]}). retrying in {wait:.1f}s"
                )
                time.sleep(wait)
    raise RuntimeError(f"LLM call '{label}' failed after {MAX_ATTEMPTS} attempts: {last}")


# ---------------------------------------------------------------------------
# Public: text completion
# ---------------------------------------------------------------------------


def generate(
    system_prompt: str,
    user_message: str,
    model: str = DEFAULT_MODEL,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    temperature: float = 0.7,
) -> str:
    """Plain text completion. Returns the assistant's text reply as a string."""
    return _call(system_prompt, user_message, model, max_tokens, temperature, "generate")


# ---------------------------------------------------------------------------
# Public: JSON completion
# ---------------------------------------------------------------------------


def _parse_json(text: str) -> Any:
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.MULTILINE).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        match = re.search(r"(\{.*\}|\[.*\])", text, re.DOTALL)
        if match:
            return json.loads(match.group(1))
        raise


def generate_json(
    system_prompt: str,
    user_message: str,
    model: str = DEFAULT_MODEL,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    temperature: float = 0.5,
) -> Any:
    """
    JSON completion. Appends a strict 'JSON only' instruction to the system
    prompt and parses the model's reply. Strips ```json fences if present.
    """
    sys_prompt = (
        system_prompt.rstrip()
        + "\n\nReturn ONLY valid JSON. No prose, no markdown fences, no commentary."
    )
    text = _call(sys_prompt, user_message, model, max_tokens, temperature, "generate_json")
    return _parse_json(text)


# ---------------------------------------------------------------------------
# Public: batched JSON completion
# ---------------------------------------------------------------------------


def generate_batch(
    system_prompt: str,
    items: Sequence[Any],
    template_fn: Callable[[list], str],
    batch_size: int = 5,
    model: str = DEFAULT_MODEL,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    temperature: float = 0.5,
) -> list:
    """
    Process `items` in chunks of `batch_size`. For each chunk:
      - call the model with the system prompt and `template_fn(chunk)` as the user message
      - expect a JSON array as reply
      - extend the result list with the parsed array elements
    If a batch fails after retries, an error placeholder is inserted for each
    item in that batch and processing continues with the next batch.
    Returns the flattened list aligned (best-effort) with the input order.
    """
    results: list = []
    if not items:
        return results

    items = list(items)
    batches = [items[i:i + batch_size] for i in range(0, len(items), batch_size)]

    for i, batch in enumerate(batches, 1):
        print(f"    [llm:batch] batch {i}/{len(batches)} ({len(batch)} items)")
        try:
            user_message = template_fn(batch)
            parsed = generate_json(
                system_prompt,
                user_message,
                model=model,
                max_tokens=max_tokens,
                temperature=temperature,
            )
            if not isinstance(parsed, list):
                raise ValueError(f"expected JSON array, got {type(parsed).__name__}")
            results.extend(parsed)
        except Exception as e:
            print(f"    [llm:batch] batch {i} failed: {e}")
            results.extend(
                [{"error": str(e), "_batch_index": i, "_position_in_batch": j}
                 for j in range(len(batch))]
            )
    return results
