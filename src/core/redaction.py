"""Pure-Python regex redaction engine and scoped CSS-blur JS injector/cleanup pair."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Sequence

from src.core.models import RedactionRule

DEFAULT_REDACTION_RULES: tuple[tuple[str, str, bool], ...] = (
    (
        "email_upn",
        r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b",
        True,
    ),
    (
        "ipv4",
        r"\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)\b",
        True,
    ),
    (
        "guid_tenant",
        r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b",
        True,
    ),
    (
        "bearer_jwt",
        r"(?:Bearer\s+[A-Za-z0-9\-._~+/]+=*|\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b)",
        True,
    ),
)


@dataclass(frozen=True, slots=True)
class RedactionMatch:
    """Single detected sensitive span in text."""

    rule_name: str
    start: int
    end: int
    matched_text: str


def compile_rule_pattern(rule: RedactionRule) -> str:
    """Return a regex pattern string for either a regex rule or literal keyword."""
    return rule.pattern if rule.is_regex else re.escape(rule.pattern)


def find_redaction_matches(text: str, rules: Sequence[RedactionRule]) -> list[RedactionMatch]:
    """Find non-overlapping sensitive matches across enabled `rules`."""
    if not text:
        return []

    raw_matches: list[RedactionMatch] = []
    for rule in rules:
        if not rule.enabled or not rule.pattern:
            continue
        pattern_str = compile_rule_pattern(rule)
        try:
            compiled = re.compile(pattern_str)
        except re.error:
            continue
        for match in compiled.finditer(text):
            if match.start() < match.end():
                raw_matches.append(
                    RedactionMatch(
                        rule_name=rule.name,
                        start=match.start(),
                        end=match.end(),
                        matched_text=match.group(0),
                    )
                )

    raw_matches.sort(key=lambda m: (m.start, -(m.end - m.start)))
    merged: list[RedactionMatch] = []
    last_end = -1
    for item in raw_matches:
        if item.start >= last_end:
            merged.append(item)
            last_end = item.end
    return merged


def redact_text(text: str, rules: Sequence[RedactionRule], mask: str = "[REDACTED]") -> str:
    """Replace sensitive spans in `text` with `mask`."""
    matches = find_redaction_matches(text, rules)
    if not matches:
        return text
    parts: list[str] = []
    cursor = 0
    for m in matches:
        parts.append(text[cursor : m.start])
        parts.append(mask)
        cursor = m.end
    parts.append(text[cursor:])
    return "".join(parts)


def build_apply_redaction_js(rules: Sequence[RedactionRule]) -> str:
    """Generate self-contained JS wrapping matching text nodes in `.bowser-redact-blur`.

    Skips `<script>`, `<style>`, `<noscript>`, `<textarea>`, and `<title>` tags and
    stores original text on `[data-bowser-redact-wrapper="1"]` for lossless cleanup.
    """
    patterns: list[str] = []
    for rule in rules:
        if not rule.enabled or not rule.pattern:
            continue
        pat = compile_rule_pattern(rule)
        try:
            re.compile(pat)
        except re.error:
            continue
        patterns.append(pat)

    patterns_json = json.dumps(patterns)
    return f"""
(() => {{
  const patterns = {patterns_json};
  if (!patterns.length || !document.body) return 0;

  let styleEl = document.getElementById("bowser-redact-style");
  if (!styleEl) {{
    styleEl = document.createElement("style");
    styleEl.id = "bowser-redact-style";
    styleEl.textContent = ".bowser-redact-blur {{ filter: blur(7px) !important; display: inline-block !important; user-select: none !important; }}";
    (document.head || document.documentElement).appendChild(styleEl);
  }}

  const compiled = [];
  for (const p of patterns) {{
    try {{ compiled.push(new RegExp(p, "g")); }} catch (_e) {{}}
  }}
  if (!compiled.length) return 0;

  const SKIP_TAGS = new Set(["SCRIPT", "STYLE", "NOSCRIPT", "TEXTAREA", "TITLE"]);
  const walker = document.createTreeWalker(
    document.body,
    NodeFilter.SHOW_TEXT,
    {{
      acceptNode(node) {{
        const parent = node.parentElement;
        if (!parent) return NodeFilter.FILTER_REJECT;
        if (SKIP_TAGS.has(parent.tagName)) return NodeFilter.FILTER_REJECT;
        if (parent.closest("[data-bowser-redact-wrapper='1'], .bowser-redact-blur")) {{
          return NodeFilter.FILTER_REJECT;
        }}
        if (!node.nodeValue || !node.nodeValue.trim()) return NodeFilter.FILTER_REJECT;
        return NodeFilter.FILTER_ACCEPT;
      }}
    }}
  );

  const textNodes = [];
  let cur;
  while ((cur = walker.nextNode())) textNodes.push(cur);

  let blurCount = 0;
  for (const node of textNodes) {{
    const text = node.nodeValue || "";
    const ranges = [];
    for (const rx of compiled) {{
      rx.lastIndex = 0;
      let m;
      while ((m = rx.exec(text)) !== null) {{
        if (m[0].length > 0) {{
          ranges.push([m.index, m.index + m[0].length]);
        }}
        if (rx.lastIndex === m.index) rx.lastIndex += 1;
      }}
    }}
    if (!ranges.length) continue;

    ranges.sort((a, b) => a[0] - b[0] || b[1] - a[1]);
    const merged = [];
    let endMax = -1;
    for (const [s, e] of ranges) {{
      if (s >= endMax) {{
        merged.push([s, e]);
        endMax = e;
      }}
    }}

    const wrapper = document.createElement("span");
    wrapper.setAttribute("data-bowser-redact-wrapper", "1");
    wrapper.dataset.bowserOriginalText = text;

    let pos = 0;
    for (const [s, e] of merged) {{
      if (s > pos) wrapper.appendChild(document.createTextNode(text.slice(pos, s)));
      const blurSpan = document.createElement("span");
      blurSpan.className = "bowser-redact-blur";
      blurSpan.textContent = text.slice(s, e);
      wrapper.appendChild(blurSpan);
      blurCount += 1;
      pos = e;
    }}
    if (pos < text.length) wrapper.appendChild(document.createTextNode(text.slice(pos)));

    if (node.parentNode) node.parentNode.replaceChild(wrapper, node);
  }}
  return blurCount;
}})();
""".strip()


def build_clear_redaction_js() -> str:
    """Generate self-contained JS restoring original text nodes and removing blur styles."""
    return """
(() => {
  try {
    const wrappers = document.querySelectorAll("[data-bowser-redact-wrapper='1']");
    for (const el of wrappers) {
      const orig = el.dataset.bowserOriginalText !== undefined
        ? el.dataset.bowserOriginalText
        : (el.textContent || "");
      const textNode = document.createTextNode(orig);
      if (el.parentNode) {
        el.parentNode.replaceChild(textNode, el);
      }
    }
    const styleEl = document.getElementById("bowser-redact-style");
    if (styleEl && styleEl.parentNode) {
      styleEl.parentNode.removeChild(styleEl);
    }
    return true;
  } catch (_e) {
    return false;
  }
})();
""".strip()
