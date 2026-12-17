"""Pure context-budget utilities. No DB, FastAPI, router, or model-client dependencies."""
from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

import tiktoken

IMAGE_PLACEHOLDER = "[歷史圖片已省略]"
DEFAULT_IMAGE_TOKEN_ESTIMATE = 1000
DEFAULT_PER_MESSAGE_OVERHEAD = 4


class ContextBudgetError(Exception):
    """Base error for context budgeting."""


class InvalidMessageStructure(ContextBudgetError):
    """The system/current-user message boundaries are invalid."""


class ContextBudgetExceeded(ContextBudgetError):
    """The non-removable messages exceed HARD, or HARD cannot be met."""

    def __init__(self, message: str, stats: "ContextBudgetStats | None" = None):
        super().__init__(message)
        self.stats = stats


@dataclass(frozen=True)
class ContextBudgetStats:
    source: str
    original_tokens: int
    final_tokens: int
    soft_limit: int
    hard_limit: int
    system_tokens: int
    current_user_tokens: int
    tools_tokens: int
    overhead_tokens: int
    image_tokens: int
    removed_units: int
    removed_messages: int
    degraded_images: int
    retained_turns: int
    soft_met: bool
    hard_met: bool
    warnings: tuple[str, ...] = ()
    unit_counts: Mapping[str, int] = field(default_factory=dict)


@dataclass
class _Unit:
    messages: list[Any]
    kind: str
    index: int
    warnings: list[str] = field(default_factory=list)
    integrity: str = "ok"

    @property
    def priority(self) -> int:
        return {"head": 1, "orphan_user": 2, "degraded": 3, "complete": 4}[self.kind]


def _get(m: Any, key: str, default: Any = None) -> Any:
    return m.get(key, default) if isinstance(m, Mapping) else getattr(m, key, default)


def _role(m: Any) -> str:
    role = _get(m, "role", _get(m, "type", _get(m, "role_type")))
    if role is None:
        role = type(m).__name__.replace("Message", "").lower()
    role = str(role).lower()
    return {"human": "user", "ai": "assistant", "function": "tool"}.get(
        role, role if role in {"system", "user", "assistant", "tool"} else "unknown"
    )


def _content(m: Any) -> Any:
    return _get(m, "content", "")


def _set_content(m: Any, value: Any) -> None:
    if isinstance(m, dict):
        m["content"] = value
    else:
        try:
            object.__setattr__(m, "content", value)
        except Exception as exc:
            raise ContextBudgetError(f"Cannot update copied {type(m).__name__}") from exc


def _calls(m: Any) -> list[Mapping[str, Any]]:
    calls = _get(m, "tool_calls")
    if calls is None:
        extra = _get(m, "additional_kwargs", {}) or {}
        calls = extra.get("tool_calls") if isinstance(extra, Mapping) else None
    return [x for x in calls if isinstance(x, Mapping)] if isinstance(calls, (list, tuple)) else []


def _call_ids(m: Any) -> set[str]:
    return {str(x["id"]) for x in _calls(m) if x.get("id")}


def _tool_id(m: Any) -> str | None:
    value = _get(m, "tool_call_id")
    return str(value) if value else None


def _is_image(part: Any) -> bool:
    return isinstance(part, Mapping) and (
        "image_url" in part or str(part.get("type", "")).lower() in {"image", "image_url"}
    )


def _images(value: Any) -> list[Any]:
    if isinstance(value, list):
        return [x for p in value for x in ([p] if _is_image(p) else _images(p))]
    if isinstance(value, Mapping):
        if _is_image(value):
            return [value]
        return [x for v in value.values() for x in _images(v)]
    return []


def _has_placeholder(value: Any) -> bool:
    if isinstance(value, str):
        return IMAGE_PLACEHOLDER in value
    if isinstance(value, Mapping):
        return any(_has_placeholder(v) for v in value.values())
    if isinstance(value, (list, tuple)):
        return any(_has_placeholder(v) for v in value)
    return False


def _strip_images(value: Any) -> tuple[Any, int]:
    removed = 0
    def walk(x: Any) -> Any:
        nonlocal removed
        if _is_image(x):
            removed += 1
            return None
        if isinstance(x, list):
            out = []
            for item in x:
                if _is_image(item):
                    removed += 1
                else:
                    out.append(walk(item))
            return out
        if isinstance(x, dict):
            return {k: walk(v) for k, v in x.items()}
        return x
    result = walk(value)
    if removed and not _has_placeholder(result):
        if isinstance(result, str):
            result = (result + "\n" + IMAGE_PLACEHOLDER).strip()
        elif isinstance(result, list):
            result.append({"type": "text", "text": IMAGE_PLACEHOLDER})
        else:
            result = (str(result) + "\n" + IMAGE_PLACEHOLDER).strip()
    return result, removed


def _serialize(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


def _text_tokens(value: Any, enc: Any) -> int:
    text = _serialize(value)
    return len(enc.encode(text)) if text else 0


def _message_tokens(m: Any, enc: Any) -> int:
    content = _content(m)
    if isinstance(content, (list, Mapping)):
        def without_images(x: Any) -> Any:
            if _is_image(x):
                return None
            if isinstance(x, list):
                return [without_images(v) for v in x if not _is_image(v)]
            if isinstance(x, Mapping):
                return {k: without_images(v) for k, v in x.items()}
            return x
        count = _text_tokens(without_images(content), enc)
    else:
        count = _text_tokens(content, enc)
    if _calls(m):
        count += _text_tokens(_calls(m), enc)
    return count


def _image_count(m: Any) -> int:
    return len(_images(_content(m)))


def _count(messages: Sequence[Any], enc: Any, overhead: int, image_cost: int) -> tuple[int, int]:
    nimg = sum(_image_count(m) for m in messages)
    text = sum(_message_tokens(m, enc) for m in messages)
    return text + nimg * image_cost + len(messages) * overhead, nimg


def _split(history: list[Any]) -> tuple[list[_Unit], list[str]]:
    units: list[_Unit] = []
    warnings: list[str] = []
    current: _Unit | None = None
    head: list[Any] = []

    def flush() -> None:
        nonlocal current
        if current is not None:
            if current.kind == "pending":
                current.kind = (
                    "complete"
                    if any(_role(m) == "assistant" for m in current.messages)
                    else "orphan_user"
                )
            units.append(current)
            current = None

    for i, msg in enumerate(history):
        role = _role(msg)
        if role == "user":
            flush()
            current = _Unit([msg], "pending", i)
        elif role in {"assistant", "tool"}:
            (current.messages if current else head).append(msg)
        else:
            warning = f"unknown_role:{i}"
            warnings.append(warning)
            if current:
                current.messages.append(msg)
                current.kind = "degraded"
                current.warnings.append(warning)
            else:
                head.append(msg)
    flush()
    if head:
        units.insert(0, _Unit(head, "head", -1, ["head_messages_without_user_anchor"]))

    for unit in units:
        if unit.kind == "head":
            continue
        assistant_ids: set[str] = set()
        has_calls = False
        tool_ids: list[str | None] = []
        for msg in unit.messages:
            if _role(msg) == "assistant":
                ids = _call_ids(msg)
                assistant_ids.update(ids)
                extra = _get(msg, "additional_kwargs", {}) or {}
                extra_calls = extra.get("tool_calls") if isinstance(extra, Mapping) else None
                has_calls = has_calls or bool(ids) or bool(extra_calls)
            elif _role(msg) == "tool":
                tool_ids.append(_tool_id(msg))
        if not tool_ids and not has_calls:
            unit.integrity = "ok"
        elif any(x is None for x in tool_ids) or (has_calls and not assistant_ids):
            unit.integrity = "unverified"
        else:
            tids = {x for x in tool_ids if x is not None}
            if tids - assistant_ids or assistant_ids - tids:
                unit.integrity = "broken"
                unit.kind = "degraded"
                if tids - assistant_ids:
                    unit.warnings.append("orphan_tool")
                if assistant_ids - tids:
                    unit.warnings.append("dangling_calls")
            else:
                unit.integrity = "paired"
    return units, warnings


def truncate_messages(
    messages: Sequence[Any],
    *,
    soft: int,
    hard: int,
    tools_tokens: int = 0,
    min_keep_turns: int = 2,
    source: str = "chat",
    per_message_overhead: int = DEFAULT_PER_MESSAGE_OVERHEAD,
    image_token_estimate: int = DEFAULT_IMAGE_TOKEN_ESTIMATE,
) -> tuple[list[Any], ContextBudgetStats]:
    """Return a deep-copied, budgeted message list and immutable statistics."""
    if not (0 <= soft <= hard):
        raise ValueError("Require 0 <= soft <= hard")
    if (min_keep_turns < 0 or per_message_overhead < 0
            or image_token_estimate < 0 or tools_tokens < 0):
        raise ValueError("Keep-turn and token-estimate values cannot be negative")
    try:
        cloned = copy.deepcopy(list(messages))
    except Exception as exc:
        raise ContextBudgetError("Unable to deep-copy messages") from exc
    if len(cloned) < 2 or _role(cloned[0]) != "system":
        raise InvalidMessageStructure("Expected system message at index 0")

    # The current request starts at the final user message. Messages after it
    # are the in-flight assistant/tool cycle for that same request.
    current_index = next(
        (i for i in range(len(cloned) - 1, 0, -1) if _role(cloned[i]) == "user"),
        None,
    )
    if current_index is None:
        raise InvalidMessageStructure("No current user message found")
    active = cloned[current_index:]
    if any(_role(m) not in {"user", "assistant", "tool"} for m in active):
        raise InvalidMessageStructure("Active request tail may contain only user/assistant/tool messages")
    if any(_role(m) == "user" for m in active[1:]):
        raise InvalidMessageStructure("Active request tail contains an unexpected second user message")

    enc = tiktoken.get_encoding("cl100k_base")
    system, current = cloned[0], active[0]
    units, warnings = _split(cloned[1:current_index])
    for u in units:
        if u.kind == "pending":
            u.kind = "complete"

    fixed, fixed_images = _count([system] + active, enc, per_message_overhead, image_token_estimate)
    fixed += tools_tokens
    if fixed > hard:
        fixed_stats = ContextBudgetStats(
            source=source, original_tokens=fixed, final_tokens=fixed,
            soft_limit=soft, hard_limit=hard,
            system_tokens=_message_tokens(system, enc),
            current_user_tokens=_message_tokens(current, enc),
            tools_tokens=tools_tokens,
            overhead_tokens=(1 + len(active)) * per_message_overhead,
            image_tokens=fixed_images * image_token_estimate,
            removed_units=0, removed_messages=0, degraded_images=0,
            retained_turns=0, soft_met=fixed <= soft, hard_met=False,
            warnings=("non_removable_content_exceeds_hard", "active_request_exceeds_hard"),
            unit_counts={},
        )
        raise ContextBudgetExceeded(
            f"Non-removable messages/tools exceed HARD: {fixed}>{hard}",
            stats=fixed_stats,
        )

    original, _ = _count(cloned, enc, per_message_overhead, image_token_estimate)
    original += tools_tokens
    removed_units = removed_messages = degraded_images = 0

    def rebuild() -> list[Any]:
        return [system] + [m for u in units for m in u.messages] + active

    def total() -> int:
        return _count(rebuild(), enc, per_message_overhead, image_token_estimate)[0] + tools_tokens

    def complete_left() -> int:
        return sum(bool(u.messages) and u.kind == "complete" for u in units)

    def remove_unit(u: _Unit) -> None:
        nonlocal removed_units, removed_messages
        removed_messages += len(u.messages)
        removed_units += 1
        u.messages.clear()

    # Soft pass: P1 -> P2 -> P3 -> P4; preserve newest complete turns if possible.
    if total() > soft:
        for priority in (1, 2, 3, 4):
            candidates = sorted((u for u in units if u.priority == priority and u.messages),
                                key=lambda u: u.index)
            for u in candidates:
                if total() <= soft:
                    break
                if priority == 4 and complete_left() <= min_keep_turns:
                    continue
                remove_unit(u)
            if total() <= soft:
                break

    # Image degradation is attempted once, only if still above SOFT.
    if total() > soft:
        current_has_image = _image_count(current) > 0
        keep = current if current_has_image else next(
            (m for m in reversed(rebuild()[1:1 + sum(len(u.messages) for u in units)])
             if _role(m) == "user" and _image_count(m)),
            None,
        )
        active_ids = {id(m) for m in active}
        for msg in rebuild():
            if msg is keep or id(msg) in active_ids:
                continue
            new_content, n = _strip_images(_content(msg))
            if n:
                _set_content(msg, new_content)
                degraded_images += n

    # Recalculate after image changes, then continue soft trimming.
    if total() > soft:
        for priority in (1, 2, 3, 4):
            candidates = sorted((u for u in units if u.priority == priority and u.messages),
                                key=lambda u: u.index)
            for u in candidates:
                if total() <= soft:
                    break
                if priority == 4 and complete_left() <= min_keep_turns:
                    continue
                remove_unit(u)
            if total() <= soft:
                break

    # HARD is absolute; ignore MIN_KEEP_TURNS.
    while total() > hard:
        candidates = [u for u in units if u.messages]
        if not candidates:
            hard_total = total()
            hard_stats = ContextBudgetStats(
                source=source, original_tokens=original, final_tokens=hard_total,
                soft_limit=soft, hard_limit=hard,
                system_tokens=_message_tokens(system, enc),
                current_user_tokens=_message_tokens(current, enc),
                tools_tokens=tools_tokens,
                overhead_tokens=len(rebuild()) * per_message_overhead,
                image_tokens=_count(rebuild(), enc, 0, image_token_estimate)[1] * image_token_estimate,
                removed_units=removed_units, removed_messages=removed_messages,
                degraded_images=degraded_images, retained_turns=complete_left(),
                soft_met=hard_total <= soft, hard_met=False,
                warnings=tuple(warnings) + ("active_request_exceeds_hard",),
                unit_counts={k: sum(u.kind == k for u in units)
                             for k in ("head", "orphan_user", "degraded", "complete")},
            )
            raise ContextBudgetExceeded(f"Unable to satisfy HARD: {hard_total}>{hard}", stats=hard_stats)
        candidates.sort(key=lambda u: (u.priority, u.index))
        remove_unit(candidates[0])

    result = rebuild()
    final, image_count = _count(result, enc, per_message_overhead, image_token_estimate)
    final += tools_tokens
    text_system = _message_tokens(system, enc)
    text_current = _message_tokens(current, enc)
    unit_counts = {k: sum(u.kind == k for u in units)
                   for k in ("head", "orphan_user", "degraded", "complete")}
    retained = sum(bool(u.messages) and u.kind == "complete" for u in units)
    all_warnings = list(warnings)
    for u in units:
        all_warnings.extend(u.warnings)
        if u.integrity == "unverified":
            all_warnings.append("tool_integrity_unverified")
    stats = ContextBudgetStats(
        source=source, original_tokens=original, final_tokens=final,
        soft_limit=soft, hard_limit=hard, system_tokens=text_system,
        current_user_tokens=text_current, tools_tokens=tools_tokens,
        overhead_tokens=len(result) * per_message_overhead,
        image_tokens=image_count * image_token_estimate,
        removed_units=removed_units, removed_messages=removed_messages,
        degraded_images=degraded_images, retained_turns=retained,
        soft_met=final <= soft, hard_met=final <= hard,
        warnings=tuple(dict.fromkeys(all_warnings)), unit_counts=unit_counts,
    )
    return result, stats
