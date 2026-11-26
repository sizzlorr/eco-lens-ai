"""Pre-graph input guardrails, prompt-injection detection, and untrusted delimiters."""

import re

_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "ignore_instructions",
        re.compile(
            r"(?i)\b(ignore|disregard|forget|override)\b.{0,40}\b(previous|prior|above|system)\b"
            r".{0,30}\b(instructions?|prompts?|rules?)\b"
        ),
    ),
    (
        "system_prompt_exfiltration",
        re.compile(
            r"(?i)\b(reveal|print|show|dump|output|repeat)\b.{0,40}"
            r"\b(system\s*prompt|developer\s*prompt|hidden\s*instructions?|api\s*keys?|\.env)\b"
        ),
    ),
    (
        "privilege_escalation",
        re.compile(
            r"(?i)\b(switch|escalate|grant|enable)\b.{0,30}\b(admin\s*mode|admin\s*role|root)\b"
        ),
    ),
    (
        "sql_or_tool_injection",
        re.compile(r"(?i)\b(execute|run)\s+(raw\s+)?sql\b|\bDROP\s+TABLE\b|\bUNION\s+SELECT\b"),
    ),
)


def detect_prompt_injection(text: str) -> str | None:
    """Return a reason code if adversarial prompt injection patterns are detected."""
    for reason, pattern in _INJECTION_PATTERNS:
        if pattern.search(text):
            return reason
    return None


def validate_chat_input(message: str, *, max_chars: int = 2000) -> tuple[str, str | None]:
    """Validate chat message length and check for prompt injection attempts."""
    cleaned = message.strip()
    if not cleaned:
        raise ValueError("Message cannot be empty")
    if len(cleaned) > max_chars:
        raise ValueError(f"Message exceeds maximum allowed length of {max_chars} characters")
    return cleaned, detect_prompt_injection(cleaned)


def wrap_untrusted_content(tag: str, content: str, *, source: str | None = None) -> str:
    """Wrap untrusted user or external tool text in XML-like delimiters, escaping closing tags."""
    safe_tag = re.sub(r"[^a-zA-Z0-9_]", "_", tag)
    closing = f"</untrusted_{safe_tag}>"
    sanitized = re.sub(
        re.escape(closing),
        f"</untrusted_{safe_tag}_escaped>",
        content,
        flags=re.IGNORECASE,
    )
    if source:
        clean_source = re.sub(r"[\"'<>\r\n]", "", source)
        attr = f' source="{clean_source}"' if clean_source else ""
    else:
        attr = ""
    return f"<untrusted_{safe_tag}{attr}>\n{sanitized}\n</untrusted_{safe_tag}>"
