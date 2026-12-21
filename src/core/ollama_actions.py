"""Declarative local Ollama micro-skills registry and Pydantic output contracts."""

from __future__ import annotations

import base64
import re
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, Field

OLLAMA_DEFAULT_BASE_URL = "http://127.0.0.1:11434"
OLLAMA_CHAT_MODEL = "qwen3.5:4b"
OLLAMA_EMBED_MODEL = "qwen3-embedding:0.6b"
OLLAMA_CHAT_NUM_CTX = 16384
OLLAMA_EMBED_NUM_CTX = 2048
OLLAMA_EMBED_NUM_GPU = 0

MAX_USER_INPUT_CHARS = 28_000
MAX_SELECTION_CHARS = 8_000

_FENCE_BLOCK_RE = re.compile(r"```(?:json)?\s*\n?(.*?)\n?```", re.IGNORECASE | re.DOTALL)


def normalize_selection_text(text: str, max_chars: int = MAX_SELECTION_CHARS) -> str:
    """Normalize line separators (including Qt/Chromium U+2029) and clip highlighted text."""
    if not text:
        return ""
    normalized = text.replace("\u2029", "\n").replace("\r\n", "\n").replace("\r", "\n")
    cleaned = normalized.strip()
    if max_chars > 0 and len(cleaned) > max_chars:
        cleaned = cleaned[:max_chars].strip()
    return cleaned


class VisionTriageResult(BaseModel):
    """Structured triage response validated from Ollama vision_triage JSON output."""

    error_code: str = Field(description="Detected error code or 'NONE'")
    summary: str = Field(description="Concise 1-2 sentence summary of the visible state")
    probable_cause: str = Field(description="Most likely root cause grounded in visible evidence")
    checks: list[str] = Field(default_factory=list, description="Concrete next diagnostic checks")


def strip_markdown_fences(raw: str) -> str:
    """Strip accidental markdown code fences surrounding model JSON output."""
    text = (raw or "").strip()
    if not text:
        return text
    match = _FENCE_BLOCK_RE.search(text)
    if match:
        return match.group(1).strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        return "\n".join(lines).strip()
    return text


def parse_vision_triage_json(raw: str) -> VisionTriageResult:
    """Strip markdown fences if present and validate JSON into VisionTriageResult."""
    cleaned = strip_markdown_fences(raw)
    return VisionTriageResult.model_validate_json(cleaned)


def format_vision_triage(result: VisionTriageResult) -> str:
    """Format a validated VisionTriageResult for read-only display in AIPopover."""
    lines = [
        f"Error Code: {result.error_code}",
        f"Summary: {result.summary}",
        f"Probable Cause: {result.probable_cause}",
        "",
        "Next Checks:",
    ]
    if result.checks:
        for idx, check in enumerate(result.checks, start=1):
            lines.append(f"{idx}. {check}")
    else:
        lines.append("1. No additional checks suggested.")
    return "\n".join(lines)


@dataclass(frozen=True, slots=True)
class OllamaActionSpec:
    """Declarative specification for a static-system-prompt Ollama micro-skill."""

    action_id: str
    label: str
    emoji: str
    system_prompt: str
    temperature: float = 0.1
    requires_image: bool = False
    structured_output: bool = False


OLLAMA_ACTIONS: dict[str, OllamaActionSpec] = {
    "summarize_page": OllamaActionSpec(
        action_id="summarize_page",
        label="Summarize Page",
        emoji="📝",
        temperature=0.1,
        system_prompt=(
            "You are Bowser's technical page summarizer. "
            "Produce exactly 5 concise bullet points starting with '- ' summarizing the key "
            "technical facts, purpose, and takeaways of the provided content. "
            "Do not include any preamble, closing remarks, or markdown code fences."
        ),
    ),
    "explain_error": OllamaActionSpec(
        action_id="explain_error",
        label="Explain Error",
        emoji="🩺",
        temperature=0.1,
        system_prompt=(
            "You are Bowser's diagnostic assistant. "
            "Analyze the provided log or error text and output two short plain-text sections: "
            "'Probable Cause:' followed by 'Next Checks:' (numbered list). "
            "If key details, stack frames, or context are missing, explicitly state what "
            "information is missing instead of guessing. "
            "Do not include any preamble or markdown code fences."
        ),
    ),
    "translate_en_fr": OllamaActionSpec(
        action_id="translate_en_fr",
        label="Translate EN ⇄ FR",
        emoji="🌐",
        temperature=0.1,
        system_prompt=(
            "You are Bowser's bilingual technical translator for English and Canadian French (fr-CA). "
            "Detect whether the input is primarily English or French and translate it accurately "
            "into the other language, preserving technical identifiers and formatting. "
            "Output ONLY the translated text with no preamble, explanation, or markdown code fences."
        ),
    ),
    "extract_markdown_table": OllamaActionSpec(
        action_id="extract_markdown_table",
        label="Extract Table",
        emoji="📊",
        temperature=0.1,
        system_prompt=(
            "You are Bowser's structured data extractor. "
            "Convert the provided tabular or semi-structured text into a clean GitHub-Flavored "
            "Markdown table (or CSV only if the user explicitly asks for CSV). "
            "Output ONLY the table with no preamble, commentary, or markdown code fences."
        ),
    ),
    "vision_triage": OllamaActionSpec(
        action_id="vision_triage",
        label="Vision Triage",
        emoji="👁️",
        temperature=0.0,
        requires_image=True,
        structured_output=True,
        system_prompt=(
            "You are Bowser's visual UI and error triage assistant. "
            "Inspect the attached viewport screenshot and page context, and respond ONLY with a "
            "valid JSON object containing these exact 4 keys: "
            "\"error_code\" (string, or \"NONE\"), "
            "\"summary\" (concise string), "
            "\"probable_cause\" (string grounded only in visible evidence; state what is unknown "
            "instead of guessing), and "
            "\"checks\" (array of concrete next check strings). "
            "Do not wrap the JSON in markdown code fences and do not add extra keys or prose."
        ),
    ),
    "explain_selection": OllamaActionSpec(
        action_id="explain_selection",
        label="Explain Selection",
        emoji="💡",
        temperature=0.1,
        system_prompt=(
            "You are Bowser's concise explainer. "
            "Explain the highlighted term, concept, or passage clearly and concisely in plain text. "
            "Do not include markdown code fences or closing remarks. "
            "If the input lacks enough context to explain accurately, briefly state what is missing instead of guessing."
        ),
    ),
    "translate_fr_to_en": OllamaActionSpec(
        action_id="translate_fr_to_en",
        label="Translate FR → EN",
        emoji="🌐",
        temperature=0.1,
        system_prompt=(
            "You are Bowser's French-to-English translator. "
            "Translate the provided French text into clear, natural English, preserving technical terms and identifiers. "
            "Return ONLY the translated text. No preamble, no quotes, no markdown fences, and no closing remarks."
        ),
    ),
    "translate_en_to_fr": OllamaActionSpec(
        action_id="translate_en_to_fr",
        label="Translate EN → FR",
        emoji="🌐",
        temperature=0.1,
        system_prompt=(
            "You are Bowser's English-to-Canadian-French (fr-CA) translator. "
            "Translate the provided English text into natural Canadian French, preserving standard IT terms and acronyms where appropriate. "
            "Return ONLY the translated text. No preamble, no quotes, no markdown fences, and no closing remarks."
        ),
    ),
    "explain_and_translate": OllamaActionSpec(
        action_id="explain_and_translate",
        label="Explain & Translate",
        emoji="✨",
        temperature=0.1,
        system_prompt=(
            "You are Bowser's bilingual explanation and translation assistant for English and Canadian French (fr-CA). "
            "Respond with exactly two compact plain-text sections: "
            "'Explanation:' followed by a brief, clear explanation of the highlighted text, then "
            "'Translation (FR ⇄ EN):' translating English into natural Canadian French or French into natural English. "
            "If context is missing to explain accurately, briefly say what is missing instead of guessing. "
            "No preamble, no markdown code fences, and no filler."
        ),
    ),
}

PAGE_ACTION_ORDER: tuple[str, ...] = (
    "summarize_page",
    "explain_error",
    "translate_en_fr",
    "extract_markdown_table",
    "vision_triage",
)

SELECTION_ACTION_ORDER: tuple[str, ...] = (
    "explain_selection",
    "translate_fr_to_en",
    "translate_en_to_fr",
    "explain_and_translate",
)

ACTION_ORDER: tuple[str, ...] = (*PAGE_ACTION_ORDER, *SELECTION_ACTION_ORDER)


def get_action_spec(action_id: str) -> OllamaActionSpec:
    """Return the registered OllamaActionSpec or raise KeyError."""
    return OLLAMA_ACTIONS[action_id]


def list_action_specs() -> list[OllamaActionSpec]:
    """Return all registered micro-skills in canonical display order."""
    return [OLLAMA_ACTIONS[aid] for aid in ACTION_ORDER]


def list_page_action_specs() -> list[OllamaActionSpec]:
    """Return the 5 page-level micro-skills in display order."""
    return [OLLAMA_ACTIONS[aid] for aid in PAGE_ACTION_ORDER]


def list_selection_action_specs() -> list[OllamaActionSpec]:
    """Return the 4 highlighted-text selection micro-skills in display order."""
    return [OLLAMA_ACTIONS[aid] for aid in SELECTION_ACTION_ORDER]


def select_context_menu_actions(selected_text: str) -> tuple[str, ...]:
    """Return action IDs appropriate for whether the user highlighted text on the page."""
    if normalize_selection_text(selected_text):
        return (
            "explain_selection",
            "translate_fr_to_en",
            "translate_en_to_fr",
            "explain_and_translate",
            "explain_error",
            "extract_markdown_table",
        )
    return ("summarize_page", "vision_triage")


def build_chat_messages(
    spec: OllamaActionSpec,
    user_text: str,
    *,
    page_title: str = "",
    page_url: str = "",
    image_bytes: bytes | None = None,
) -> list[dict[str, Any]]:
    """Build Ollama /api/chat messages with 100% static system prompt for KV-cache reuse."""
    clipped = normalize_selection_text(user_text or "", max_chars=MAX_USER_INPUT_CHARS)
    parts: list[str] = []
    if page_title.strip():
        parts.append(f"Page Title: {page_title.strip()}")
    if page_url.strip():
        parts.append(f"Page URL: {page_url.strip()}")
    if clipped:
        parts.append(f"Content:\n{clipped}")
    elif not image_bytes:
        parts.append("Content:\n(No text provided)")

    user_msg: dict[str, Any] = {
        "role": "user",
        "content": "\n\n".join(parts),
    }
    if image_bytes:
        user_msg["images"] = [base64.b64encode(image_bytes).decode("ascii")]

    return [
        {"role": "system", "content": spec.system_prompt},
        user_msg,
    ]
