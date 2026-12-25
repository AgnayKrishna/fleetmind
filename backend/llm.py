"""Talks to Claude, either through the Claude Code CLI (your Claude subscription login)
or through the Claude API with the official anthropic SDK (a paid API key).

AGENT_MODE env var:
  auto   (default) use Claude Code if the `claude` command exists, else rules
  claude force Claude Code: the owner's own demo. Also answers the chat and writes the GTM drafts
  api    Claude API with ANTHROPIC_API_KEY from the environment (never committed). Only for exceptions
         (breakdowns, conflicts, messy orders), and only through ai.py: checked output, timeouts and a daily
         cost cap per company. Without the key everything runs on rules
  rules  never call an LLM (use this on Railway)

This file only carries a request there and an answer back. What is asked, what an answer may do and what it may cost
is in ai.py. Nothing here logs a prompt or an answer.

API settings: API_ORCHESTRATOR_MODEL (decisions, default claude-sonnet-5-5), API_SPECIALIST_MODEL (order messages, default
claude-haiku-5-5), API_MAX_TOKENS (2048, thinking included), API_EFFORT (low; empty for a model without effort), and,
only if the price list below is out of date, API_PRICE_<ROLE>_IN / _OUT in USD per million tokens.

Docs read 2026-12-22, checked again 2026-12-23:
  models   https://platform.claude.com/docs/en/models/overview
  prices   https://platform.claude.com/docs/en/about-claude/pricing
  answers  https://platform.claude.com/docs/en/build-with-claude/structured-outputs (guaranteed to follow the schema up to
           Claude 5.5; claude-sonnet-5-6 costs the same but may miss it, so 5.5 stays the default)
  effort   https://platform.claude.com/docs/en/build-with-claude/effort
  the CLI  https://code.claude.com/docs/en/cli-reference
"""
import glob
import json
import logging
import math
import os
import re
import shutil
import subprocess
import tempfile
import threading
from collections import deque, namedtuple

from .errorlog import note

MODELS = {"orchestrator": os.getenv("ORCHESTRATOR_MODEL", "sonnet"),
          "specialist": os.getenv("SPECIALIST_MODEL", "haiku")}
API_MODELS = {"orchestrator": os.getenv("API_ORCHESTRATOR_MODEL", "claude-sonnet-5-5"),
              "specialist": os.getenv("API_SPECIALIST_MODEL", "claude-haiku-5-5")}
# USD per million tokens (input, output), standard prices. Haiku 5.5 costs more above 100,000 tokens; ai.py sends far less.
PRICES = {"claude-fable-5-2": (8, 40), "claude-opus-5-6": (4, 20), "claude-opus-5-5": (4, 20), "claude-opus-5": (5, 25),
          "claude-sonnet-5-6": (2, 10), "claude-sonnet-5-5": (2, 10), "claude-sonnet-5": (2, 10),
          "claude-sonnet-4-6": (3, 15), "claude-haiku-5-5": (0.10, 0.50), "claude-haiku-4-5": (1, 5)}
UNKNOWN_PRICE = (15, 75)       # a model that isn't listed counts as the dearest one, so the cap still holds
API_MAX_TOKENS = int(os.getenv("API_MAX_TOKENS", "2048"))
API_EFFORT = os.getenv("API_EFFORT", "low").strip()
TIMEOUT = int(os.getenv("CLAUDE_TIMEOUT", "60"))

log = logging.getLogger("fleetmind.llm")
_status = {"mode": "rules", "claude_path": None, "calls": 0, "errors": 0, "last_error": None,
           "usage": {"input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0}}
_calls = deque(maxlen=50)      # last API calls: model, role, tokens, cost
_client = None                 # anthropic.Anthropic in api mode (tests swap in a fake)
_lock = threading.Lock()
_workdir = tempfile.mkdtemp(prefix="fleetmind_claude_")  # empty dir, so no project files get loaded


def _find_claude():
    """Locate the Claude Code CLI: CLAUDE_PATH env var, then PATH, then the copy
    bundled with the Claude desktop app on Windows (newest version wins)."""
    explicit = os.getenv("CLAUDE_PATH", "").strip()
    if explicit and os.path.isfile(explicit):
        return explicit
    path = shutil.which("claude")
    if path:
        return path
    local = os.getenv("LOCALAPPDATA")
    if local:
        found = glob.glob(os.path.join(local, "Claude-Data", "*", "claude-code", "*", "*", "claude.exe"))
        if found:
            return max(found, key=os.path.getmtime)
    return None


def _make_client():
    """Official SDK client. The key is read from ANTHROPIC_API_KEY by the SDK; it is never logged."""
    import anthropic
    return anthropic.Anthropic(max_retries=0)        # ai.py gives every call its timeout and decides about a retry


def init():
    global _client
    want = os.getenv("AGENT_MODE", "auto").lower()
    _status["last_error"] = None
    if want == "api":
        _status["claude_path"] = None
        if not os.getenv("ANTHROPIC_API_KEY", "").strip():
            _status["mode"] = "rules"
            _status["last_error"] = "AGENT_MODE=api but ANTHROPIC_API_KEY is not set"
            return _status["mode"]
        try:
            _client = _make_client()
            _status["mode"] = "api"
        except Exception as e:  # noqa: BLE001 - e.g. the anthropic package is not installed
            _status["mode"] = "rules"
            _status["last_error"] = f"AGENT_MODE=api but the Claude API client failed: {e}"[:300]
        return _status["mode"]
    path = _find_claude()
    _status["claude_path"] = path
    if want == "rules" or (want == "auto" and not path):
        _status["mode"] = "rules"
    elif path:
        _status["mode"] = "claude"
    else:
        _status["mode"] = "rules"
        _status["last_error"] = "AGENT_MODE=claude but the `claude` command was not found"
    return _status["mode"]


def status():
    out = dict(_status, models=API_MODELS if _status["mode"] == "api" else MODELS)
    out["usage"] = dict(_status["usage"], cost_usd=round(_status["usage"]["cost_usd"], 4))
    out["recent_calls"] = list(_calls)[-10:] if _status["mode"] == "api" else []
    return out


def public_status():
    """For a company's own dashboard: is the AI on and working. Nothing about other companies' use, cost or errors."""
    return {"mode": _status["mode"], "calls": 0, "errors": 0, "last_error": None}


def enabled():
    """Free questions (chat, GTM drafts): only with the owner's own subscription, never on the paid API."""
    return _status["mode"] == "claude"


def api_ready():
    return _status["mode"] == "api" and _client is not None


def model_label(role):
    """How the dashboard names the model behind a decision."""
    if _status["mode"] == "api":
        return f"{API_MODELS[role]} via Claude API"
    return f"Claude {MODELS[role].capitalize()} via Claude Code"


def prices(role):
    """USD per million tokens (input, output) of this role's API model."""
    listed = PRICES.get(API_MODELS[role], UNKNOWN_PRICE)
    return tuple(float(os.getenv(f"API_PRICE_{role.upper()}_{way}") or p) for way, p in zip(("IN", "OUT"), listed))


def estimate_cost(role, input_tokens, output_tokens):
    p_in, p_out = prices(role)
    return (input_tokens * p_in + output_tokens * p_out) / 1_000_000


Reply = namedtuple("Reply", "text stop_reason input_tokens output_tokens")     # tokens None: the usage is not known


class CallFailed(Exception):
    """outcome: "timeout" or "error". retry: worth one more try. billed: Anthropic may still charge for it."""
    def __init__(self, outcome, why, retry=False, billed=True):
        super().__init__(why)
        self.outcome, self.why, self.retry, self.billed = outcome, why, retry, billed


def send(system, prompt, schema, role, timeout):
    """One Claude API request, no retry. The answer is JSON that should follow the schema; ai.py checks it."""
    import anthropic
    config = {"format": {"type": "json_schema", "schema": schema}} | ({"effort": API_EFFORT} if API_EFFORT else {})
    try:
        msg = _client.messages.create(model=API_MODELS[role], max_tokens=API_MAX_TOKENS, system=system, timeout=timeout,
                                      messages=[{"role": "user", "content": prompt}], output_config=config)
    except anthropic.APITimeoutError:
        raise CallFailed("timeout", "no answer in time", retry=True) from None
    except anthropic.APIStatusError as e:
        code = e.status_code
        raise CallFailed("error", f"HTTP {code}", retry=code in (408, 409, 429) or code >= 500,
                         billed=code >= 500 and code != 529) from None
    except anthropic.APIConnectionError:
        raise CallFailed("error", "no connection", retry=True) from None
    except Exception as e:  # noqa: BLE001 - the caller falls back to the rules
        raise CallFailed("error", type(e).__name__) from None
    texts = [b.text for b in msg.content if getattr(b, "type", "") == "text"]
    u = getattr(msg, "usage", None)
    tin = [getattr(u, k, None) for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")]
    tout = getattr(u, "output_tokens", None)
    known = tin[0] is not None and tout is not None
    return Reply(texts[-1] if texts else "", getattr(msg, "stop_reason", None),
                 sum(int(x or 0) for x in tin) if known else None, int(tout) if known else None)


def record(role, tin=0, tout=0, cost=0.0, error=None):
    """Totals since the start, for FleetMind's own staff (status). error: a short reason, never a prompt or an answer."""
    note("claude", error)
    with _lock:
        _status["calls"] += 1
        if error:
            _status["errors"] += 1
            _status["last_error"] = error[:300]
        _status["usage"]["input_tokens"] += tin
        _status["usage"]["output_tokens"] += tout
        _status["usage"]["cost_usd"] += cost
        _calls.append({"model": API_MODELS[role], "role": role, "input_tokens": tin, "output_tokens": tout,
                       "cost_usd": round(cost, 6), "error": error})


# No tools, no MCP servers, no skills: a hijacked answer is only text. "" switches every built-in tool off.
CLI_FLAGS = ["--tools", "", "--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence"]


_mine = threading.local()       # .usage: what this thread's last ask() used


def cli_usage():
    """(input tokens, output tokens, USD at list price) of this thread's last ask(), once. USD None: not known."""
    usage, _mine.usage = getattr(_mine, "usage", None), None
    return usage or (0, 0, None)


def _note_usage(data):
    """Claude Code's own figures. Whatever is missing or odd counts as not known."""
    try:
        u, cost = data.get("usage") or {}, data.get("total_cost_usd")
        tin = sum(int(u.get(k) or 0) for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
        cost = float(cost) if isinstance(cost, (int, float)) and math.isfinite(cost) and cost >= 0 else None
        _mine.usage = (tin, int(u.get("output_tokens") or 0), cost)
    except (AttributeError, TypeError, ValueError, OverflowError):
        _mine.usage = None


def ask(prompt: str, role: str = "specialist") -> str | None:
    """Send one prompt to Claude Code (your subscription). Returns text, or None on failure and in every other mode.
    Called only by ai.py, which logs the call and checks the company's cap."""
    _mine.usage = None
    if not enabled():
        return None
    env = dict(os.environ)
    # Make sure the CLI uses the subscription login, never a billed API key.
    env.pop("ANTHROPIC_API_KEY", None)
    cmd = [_status["claude_path"], "-p", "--output-format", "json", "--model", MODELS[role], *CLI_FLAGS]
    try:
        res = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8",
                             timeout=TIMEOUT, cwd=_workdir, env=env)
        with _lock:
            _status["calls"] += 1
        out = res.stdout.strip()
        if res.returncode != 0:
            try:
                data = json.loads(out)
                msg = data.get("result")
                _note_usage(data)
            except Exception:  # noqa: BLE001
                msg = None
            raise RuntimeError((msg or res.stderr or out or "non-zero exit").strip()[:300])
        try:
            data = json.loads(out)
            _note_usage(data)
            if data.get("is_error"):
                raise RuntimeError(str(data.get("result"))[:300])
            note("claude")
            return str(data.get("result", "")).strip()
        except json.JSONDecodeError:
            return out
    except Exception as e:  # noqa: BLE001
        note("claude", e)
        with _lock:
            _status["errors"] += 1
            _status["last_error"] = str(e)[:300]
        return None


def ask_json(prompt: str, role: str = "specialist") -> dict | None:
    text = ask(prompt + "\n\nReply with ONLY a JSON object, no markdown, no extra text.", role)
    if not text:
        return None
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
