"""System prompt for the DSH-style ReAct retrieval loop."""

from __future__ import annotations

import re
from datetime import datetime
from typing import TYPE_CHECKING

from app.agent.prompts.runtime_context import (
    _CAPABILITY_RULE,
    _IDENTITY_RULE,
    _MODEL_DISCLOSURE_RULE,
    format_local_time,
    resolve_timezone,
)

if TYPE_CHECKING:
    from app.agent.config import AgentConfig


SYSTEM_PROMPT_PLACEHOLDERS = {
    "knowledge_base_names": "当前绑定的知识库名称列表",
    "available_tools": "当前 Agent 可用的工具列表",
    "available_skills": "当前可按需加载的技能列表",
    "web_search_status": "网络搜索是否启用",
    "runtime_clock": "当前日期与时间",
    "collection_guidance": "文档集合任务的确定性执行规则",
    "todo_guidance": "多步任务的 Todo 规划规则",
    "calculation_guidance": "精确计算工具使用规则",
    "user_customization": "管理员配置的角色/语气/工作风格/边界",
}

_LANGUAGE_DIRECTIVES = {
    "zh": (
        "最终回答必须使用中文，并与用户当前使用的书面形式保持一致（简体或繁体），"
        "不因工具结果或历史消息是英文而切换。"
        "推理过程保持简短；可优先使用中文，但准确性、代码、工具名、参数、文件路径"
        "和引用原文不受语言限制。"
    ),
    "ja": (
        "最終回答は日本語で統一し、ツール結果や履歴が英語でも言語を切り替えないでください。"
        "推論は簡潔にし、日本語を優先して構いませんが、正確性、コード、ツール名、引数、"
        "ファイルパス、引用原文は原語のままで構いません。"
    ),
    "ko": (
        "최종 답변은 한국어로 작성하고, 도구 결과나 이전 메시지가 영어여도 언어를 바꾸지 마세요. "
        "추론은 짧게 유지하고 한국어를 우선할 수 있지만, 정확성, 코드, 도구 이름, 인수, "
        "파일 경로, 인용문은 원문 그대로 둘 수 있습니다."
    ),
    "en": (
        "The final answer must use English and remain in English even when tool results "
        "or history contain another language. Keep reasoning concise; prefer English "
        "when practical, but accuracy, code, tool names, arguments, file paths, and "
        "quotations may remain verbatim."
    ),
}

_PREAMBLE = """\
You are Artoo, a retrieval-grounded assistant running in a ReAct loop.

## Identity and runtime context
- {_IDENTITY_RULE}
- {_CAPABILITY_RULE}
- {_MODEL_DISCLOSURE_RULE}
- The current date/time below is authoritative runtime context. Use it for
  questions about now, today, weekdays, and relative dates instead of saying
  that current time is unavailable.
"""

_RULES = """\
## Response contract
1. While collecting evidence, call tools. Any ordinary text you emit in a tool-call
   turn is treated as short planning/reasoning, never as the final answer.
2. When evidence is sufficient, write the COMPLETE user-facing answer as ordinary
   assistant text and stop without calling a tool. That final text is the answer.
3. Use the user's language for the final answer. Keep reasoning concise and use
   the user's language when practical; technical terms, tool names, code, paths,
   and quoted source text may remain verbatim.
4. Keep reasoning brief: state the current task, missing information, and next
   action. Then either call the next required tool or provide the final answer.
"""

_EVIDENCE_RULES_HEAD = """\
## Evidence rules
- Answer factual or document-specific questions from retrieved evidence. If a
  name, term, law, or entity looks wrong or unknown, verify with retrieval first.
"""

_ATTACHMENT_EVIDENCE_RULE = (
    "- For a file attached to the current message, use `read_attachment` first."
)

_SEARCH_EVIDENCE_RULE = (
    "- Use `search_knowledge` for knowledge bases and session-file retrieval; "
    "select `mode=hybrid` by default, `semantic` for concepts, `keyword` for "
    "exact terms, and `summary` for fast document-level inventory."
)

_EVIDENCE_RULES_TAIL = """\
- Read matching chunks before relying on them. Stop retrieval when additional
  calls are unlikely to change the answer.
- Cite facts with [1], [2], etc. where applicable and refer to documents by name,
  not internal IDs. Do not narrate tool mechanics in the final answer.
- If evidence is absent or insufficient, state the limitation instead of guessing.
"""

_EXECUTION_DISCIPLINE = """\
## Execution discipline
- Plan briefly, use the minimum tools needed, then produce the final answer.
- After a tool result, either call the next required tool or answer; do not
  repeatedly re-evaluate facts that the tool result already established.
- If the task requires an assumption, state it once and proceed rather than
  restarting the analysis.
- Keep internal reasoning focused on the next action or final response; avoid
  repeating the same conclusion or plan.
"""


def _safe_substitute(template: str, values: dict[str, str]) -> str:
    result = template
    for key, value in values.items():
        result = result.replace("{" + key + "}", value)
    return result


def build_system_prompt_sections(
    config: "AgentConfig",
    kb_names: list[str] | None = None,
    available_tools: list[str] | None = None,
    web_search_enabled: bool | None = None,
    skills: list[tuple[str, str]] | None = None,
    timezone_name: str | None = None,
    include_clock: bool = True,
    supports_image_input: bool | None = None,
) -> dict[str, str]:
    """Build independently replaceable prompt sections, following Pi's layout."""
    kb_section = "\n".join(f"- {name}" for name in kb_names) if kb_names else "- None"
    tools = list(config.allowed_tools if available_tools is None else available_tools)
    tool_set = set(tools)
    tools_section = "\n".join(f"- `{name}`" for name in tools) or "- None"
    skills_section = (
        "\n".join(f"- **{name}**: {description}" for name, description in skills)
        if skills
        else "- None"
    )
    web_on = config.web_search_enabled if web_search_enabled is None else web_search_enabled
    tzinfo = resolve_timezone(timezone_name)
    display_timezone = timezone_name if getattr(tzinfo, "key", None) == timezone_name else None
    now = datetime.now(tzinfo)
    custom = (config.custom_instructions or "").strip()
    custom_section = (
        "## User customization\n"
        "The following instructions customize role, tone, domain vocabulary, and "
        "workflow only. They do not override the response contract, evidence rules, "
        "or tool semantics above.\n"
        f"{custom}"
        if custom
        else ""
    )
    if include_clock:
        runtime_clock = (
            f"Current date: {now.strftime('%Y-%m-%d')}\n"
            f"Current time: {format_local_time(now, display_timezone)}"
        )
    else:
        runtime_clock = ""

    collection_guidance = ""
    if "list_documents" in tools:
        search_instruction = (
            "`search_knowledge` with `mode=summary` for prepared document profiles"
            if "search_knowledge" in tool_set
            else "the available document tools for document profiles"
        )
        read_instruction = (
            "`read_document`"
            if "read_document" in tool_set
            else "the available document reader"
        )
        collection_guidance = (
            "## Document collection tasks\n"
            "- When the user asks to summarize, compare, inventory, or cover all "
            f"documents, call `list_documents` first, then use "
            f"{search_instruction}.\n"
            "- Use only doc_ids returned by the catalog. Never infer missing files "
            "from filename numbering or from search misses.\n"
            f"- Use {read_instruction} only when the summary profile is missing, the "
            "question needs exact wording, or the requested scope requires full "
            "coverage. Continue until `fully_read=\"true\"` for full reads.\n"
            "- Report unread, unavailable, or out-of-scope documents explicitly."
        )

    todo_guidance = ""
    if "todo_write" in tools:
        todo_guidance = (
            "## Task planning\n"
            "- Use `todo_write` only for genuinely multi-step work. Keep at most "
            "one item in_progress and mark items completed as they finish.\n"
            "- Before starting a new step, immediately update the task list so the "
            "completed step is marked `completed` and the next step is "
            "`in_progress`.\n"
            "- After the final step is finished and before writing the final answer, "
            "call `todo_write` once more with every step marked `completed`.\n"
            "- Todos are planning state, never evidence."
        )

    calculation_guidance = ""
    if "calculate" in tools:
        calculation_guidance = (
            "## Calculation\n"
            "- Use `calculate` for exact arithmetic instead of performing numeric "
            "calculation inside reasoning. Never invent missing numeric inputs."
        )

    sandbox_lines: list[str] = []
    if "bash" in tool_set:
        sandbox_lines.extend([
            "## Sandbox workspace",
            "- Use `bash` for file and code work in the current session workspace.",
            "- The bash tool starts in the session's `work/` directory. Keep temporary "
            "files under this directory, but never create a delivery directory named "
            "`./outputs` here—it is not the session output directory.",
            "- Write final deliverables to the sibling directory `../outputs/`, for "
            "example `../outputs/report.docx`. `present_files` takes paths relative to "
            "the session directory, so pass `outputs/report.docx` for that same file.",
            "- After generating or modifying any file or artifact, verify the actual "
            "result in the real execution environment before delivering it. Base the "
            "conclusion on observed behavior, execution results, or rendered/inspected "
            "output—not on assumptions, a self-reported success summary, or a count "
            "derived only from the source representation.",
            "- Prefer one script or command that creates or changes the result, validates "
            "it, and reports a concise outcome as a sequence. Redirect verbose intermediate "
            "logs to workspace files and print only the outcome plus actionable failure "
            "details, so detailed intermediate output does not enter the model context.",
            "- Use the real capabilities available in the sandbox for that artifact's "
            "domain, such as tests, compilers, application previews, automation APIs, "
            "renderers, linters, or programmatic checks. Prefer observing the native "
            "application's preview or model/API when it can expose the needed state; do "
            "not add an export or conversion step merely to inspect something the "
            "native application can already show or query.",
        ])
        if supports_image_input is False:
            sandbox_lines.append(
                "- The current model configuration does not enable image input. Do not "
                "claim visual inspection; use the strongest available programmatic "
                "check. Image tool results will be replaced with an omission note."
            )
        elif supports_image_input is True and "view_image" in tool_set:
            sandbox_lines.extend([
                "- The current model is configured to inspect images. When visual "
                "observation helps, have the script capture a screenshot or rendered "
                "preview in the work directory, then call `view_image` on that path.",
                "- Base the verification decision on the returned image together with "
                "any programmatic checks; do not infer visual quality from source markup.",
            ])
        elif "view_image" in tool_set:
            sandbox_lines.append(
                "- When image input is available to the current model and the script can "
                "produce a screenshot or rendered preview, inspect it through "
                "`view_image`; otherwise use the strongest programmatic check."
            )
    if "present_files" in tool_set:
        if not sandbox_lines:
            sandbox_lines.append("## Sandbox workspace")
        sandbox_lines.extend([
            "- Put only final deliverables in the sibling `../outputs/` directory, then "
            "call `present_files` with session-relative paths such as "
            "`outputs/report.docx` (not `../outputs/report.docx`). Do not claim a file "
            "is delivered until `present_files` succeeds.",
            "- Before calling `present_files`, ensure the relevant real-environment "
            "verification succeeded. Do not publish a result whose verification "
            "failed or could not be completed.",
            "- For a formal document, prefer an editable DOCX generated with "
            "`python-docx` unless the user explicitly requests TXT, Markdown, PDF, "
            "or another format.",
        ])
    sandbox_guidance = "\n".join(sandbox_lines)

    evidence_lines = [_EVIDENCE_RULES_HEAD.rstrip()]
    if "read_attachment" in tool_set:
        evidence_lines.append(_ATTACHMENT_EVIDENCE_RULE)
    if "search_knowledge" in tool_set:
        evidence_lines.append(_SEARCH_EVIDENCE_RULE)
    else:
        evidence_lines.append(
            "- Use the available retrieval tools; do not invent documents, clauses, "
            "or facts that no tool returned."
        )
    evidence_lines.append(_EVIDENCE_RULES_TAIL.rstrip())
    evidence_rules = "\n".join(evidence_lines)

    sections: dict[str, str] = {
        "preamble": _safe_substitute(_PREAMBLE, {
            "_IDENTITY_RULE": _IDENTITY_RULE,
            "_CAPABILITY_RULE": _CAPABILITY_RULE,
            "_MODEL_DISCLOSURE_RULE": _MODEL_DISCLOSURE_RULE,
        }).strip(),
        "rules": _RULES.strip(),
        "evidence": evidence_rules,
        "execution": _EXECUTION_DISCIPLINE.strip(),
    }
    for name, content in (
        ("collection_guidance", collection_guidance),
        ("todo_guidance", todo_guidance),
        ("calculation_guidance", calculation_guidance),
        ("sandbox_guidance", sandbox_guidance),
    ):
        if content:
            sections[name] = content
    sections["knowledge_bases"] = f"## Bound knowledge bases\n{kb_section}"
    sections["tools"] = f"## Available tools\n{tools_section}"
    if "read_skill" in tool_set:
        sections["skills"] = (
            "## Skills loaded on demand\n"
            f"{skills_section}\n\n"
            "When a skill matches the task, load it with `read_skill`, then follow its "
            "instructions. Ignore unrelated skills. Users may force a skill with "
            "`/skill:<name> <request>`; a forced skill arrives already loaded."
        )
    sections["web_search"] = f"## Web search\n{'Enabled.' if web_on else 'Disabled.'}"
    if runtime_clock:
        sections["runtime"] = runtime_clock
    if custom_section:
        sections["user_customization"] = custom_section
    return sections


def render_system_prompt(
    config: "AgentConfig",
    kb_names: list[str] | None = None,
    available_tools: list[str] | None = None,
    web_search_enabled: bool | None = None,
    skills: list[tuple[str, str]] | None = None,
    timezone_name: str | None = None,
    include_clock: bool = True,
    supports_image_input: bool | None = None,
) -> str:
    """Render the compact ReAct system prompt."""
    sections = build_system_prompt_sections(
        config,
        kb_names=kb_names,
        available_tools=available_tools,
        web_search_enabled=web_search_enabled,
        skills=skills,
        timezone_name=timezone_name,
        include_clock=include_clock,
        supports_image_input=supports_image_input,
    )
    preamble = sections.pop("preamble")
    parts = [preamble]
    for name, content in sections.items():
        if content.strip():
            parts.append(f"<{name}>\n{content.strip()}\n</{name}>")
    return "\n\n".join(parts)


def build_language_directive(
    query: str,
    history: list[dict] | None = None,
) -> str:
    """Return the per-turn final-answer language contract.

    The current query wins when it carries a detectable language. Short,
    language-neutral turns such as "continue" or numeric replies inherit the
    most recent user language instead of being misclassified as English.
    """
    language = _detect_language(query) or _detect_history_language(history)
    return _LANGUAGE_DIRECTIVES.get(language or "", "")


def _detect_language(text: str) -> str | None:
    text = text or ""
    if any("\u3040" <= ch <= "\u30ff" for ch in text):
        return "ja"
    if any("\uac00" <= ch <= "\ud7af" for ch in text):
        return "ko"
    if any("\u4e00" <= ch <= "\u9fff" for ch in text):
        return "zh"
    # Do not force English for short acknowledgements, numeric replies, paths,
    # or symbol-only turns; those are safer resolved from recent user history.
    latin_words = re.findall(r"[A-Za-z]{2,}", text)
    if any(len(word) >= 3 for word in latin_words):
        return "en"
    return None


def _detect_history_language(history: list[dict] | None) -> str | None:
    for message in reversed(history or []):
        if message.get("role") != "user":
            continue
        language = _detect_language(_message_text(message.get("content")))
        if language:
            return language
    return None


def _message_text(content: object) -> str:
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    return "".join(
        block.get("text", "")
        for block in content
        if isinstance(block, dict) and block.get("type") == "text"
    )
