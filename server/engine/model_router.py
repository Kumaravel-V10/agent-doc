"""
One place that knows how each model family wants to be called.

Three roles are routed independently, because they are genuinely different
jobs with different cost profiles:

    navigate  — read a screenshot plus an accessibility tree and pick the one
                right element. The hardest reasoning in the app, and the most
                expensive: roughly one call per action, 60-80 per run.
    write     — long-form prose for a section. Quality matters, latency less.
    embed     — handled separately in embedding_engine.py.

Why this module exists: the reasoning families (gpt-5, o1, o3, o4) reject
`temperature` outright rather than ignoring it, and they renamed `max_tokens`
to `max_completion_tokens`. Fifteen call sites each passing `temperature=0.3`
means switching to GPT-5 is fifteen edits and a runtime error for every one
that is missed — after the run has already spent its budget. So call sites
state intent ("I want low variance") and this module decides whether that is
expressible for the target model.
"""
import os
import re
from typing import Any, Dict, List, Optional

# Families that reject `temperature` and use `max_completion_tokens`.
_REASONING_MODEL_RE = re.compile(r"(^|[-/_])(gpt-5|o1|o3|o4)([-.]|$)", re.I)

# Parameters a server may reject by name; on rejection they are dropped and the
# call retried once. Model families change faster than this code does, and a
# failed call late in a run is expensive to redo.
_DROPPABLE = ("reasoning_effort", "verbosity", "temperature", "response_format")

_UNSUPPORTED_RE = re.compile(
    r"unsupported|unrecognized|unknown|not supported|does not support|invalid[_ ]request",
    re.I,
)


def is_reasoning_model(model: str) -> bool:
    return bool(_REASONING_MODEL_RE.search(model or ""))


def navigation_model() -> str:
    """Model for decide/evaluate vision calls."""
    return os.getenv("NAVIGATION_MODEL") or os.getenv("OPENAI_MODEL", "gpt-4o")


def writer_model() -> str:
    """Model for prose. Falls back to the general model."""
    return os.getenv("WRITER_MODEL") or os.getenv("OPENAI_MODEL", "gpt-4o")


def general_model() -> str:
    return os.getenv("OPENAI_MODEL", "gpt-4o")


def _param_name_in_error(message: str) -> Optional[str]:
    for name in _DROPPABLE:
        if name in message:
            return name
    return None


def build_kwargs(
    model: str,
    messages: List[Dict[str, Any]],
    *,
    temperature: Optional[float] = None,
    max_tokens: Optional[int] = None,
    response_format: Optional[Dict[str, Any]] = None,
    reasoning_effort: Optional[str] = None,
    **extra: Any,
) -> Dict[str, Any]:
    """Translate a call's intent into the kwargs this model actually accepts."""
    kwargs: Dict[str, Any] = {"model": model, "messages": messages, **extra}
    reasoning = is_reasoning_model(model)

    if temperature is not None and not reasoning:
        # Reasoning models accept only the default; sending 0.3 is a hard error,
        # so the request for low variance is simply dropped for them.
        kwargs["temperature"] = temperature

    if max_tokens is not None:
        # Reasoning models spend tokens on hidden reasoning before emitting a
        # single visible one. A budget tuned for gpt-4o can be consumed
        # entirely by that, returning an empty string, so give them headroom.
        if reasoning:
            kwargs["max_completion_tokens"] = max(max_tokens * 4, 4000)
        else:
            kwargs["max_completion_tokens"] = max_tokens

    if response_format is not None:
        kwargs["response_format"] = response_format

    if reasoning:
        effort = reasoning_effort or os.getenv("REASONING_EFFORT")
        if effort:
            kwargs["reasoning_effort"] = effort

    return kwargs


async def complete(client, model: str, messages: List[Dict[str, Any]], **intent: Any):
    """Run one chat completion, adapting parameters to the model family.

    On a parameter-rejection error the offending parameter is dropped and the
    call retried once, so a model that gains or loses a knob degrades instead
    of failing a run that has already cost real money.
    """
    kwargs = build_kwargs(model, messages, **intent)

    try:
        return await client.chat.completions.create(**kwargs)
    except Exception as e:
        message = str(e)
        if not _UNSUPPORTED_RE.search(message):
            raise
        offending = _param_name_in_error(message)
        if not offending or offending not in kwargs:
            raise
        kwargs.pop(offending)
        return await client.chat.completions.create(**kwargs)


def describe() -> Dict[str, str]:
    """Current routing, for logging and the /api/stats payload."""
    return {
        "general": general_model(),
        "navigation": navigation_model(),
        "writer": writer_model(),
        "embedding": os.getenv("EMBEDDING_MODEL", "text-embedding-3-large"),
        "reasoning_family": str(is_reasoning_model(navigation_model())),
    }
