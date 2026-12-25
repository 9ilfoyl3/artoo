"""AnyOCR public API v1 Provider

Adapts the MinerU 4.0.12 public contract over the Tasks API:

1. ``POST {api_url}/v1/tasks`` with multipart ``files``
2. poll ``GET /v1/tasks/{task_id}`` until terminal
3. read ``GET /v1/tasks/{task_id}/result?response_format=json``
4. use inline Markdown or download ``output_files.markdown.file_id``

``api_url`` is the service base URL, optionally ending in ``/v1``.
"""

from __future__ import annotations

import asyncio
import os
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx

from ..errors import OCRError, OCRResponseFormatError
from ..provider import (
    INPUT_DOCUMENT,
    INPUT_IMAGE,
    INPUT_PDF,
    OCRCapability,
    OCRProvider,
    OCRResult,
    PageOCRResult,
)
from ..registry import register_provider

_TASK_TIERS = frozenset({"flash", "basic", "balanced", "standard"})
_OCR_MODES = frozenset({"auto", "txt", "ocr"})
_TERMINAL_TASK_STATUSES = frozenset({"completed", "partial", "failed", "canceled"})
_TERMINAL_FILE_STATUSES = frozenset({"completed", "failed"})
_DEFAULT_POLL_INTERVAL = 2.0
_MAX_POLL_INTERVAL = 30.0


class AnyOCRError(OCRError):
    """AnyOCR task lifecycle or transport failure."""


@register_provider("anyocr")
class AnyOCRProvider(OCRProvider):
    """MinerU 4.0.12 public API adapter."""

    capability = OCRCapability(
        accepts=frozenset({INPUT_DOCUMENT, INPUT_IMAGE, INPUT_PDF}),
        outputs_markdown=True,
        paginated=True,
        recommended_timeout=600.0,
        page_aligned=True,
    )

    def __init__(
        self,
        api_url: str,
        api_key: str = "",
        timeout: float = 600.0,
        extra_config: dict | None = None,
    ) -> None:
        self._base_url = self._normalize_base_url(api_url)
        self._api_key = (api_key or "").strip()
        self._timeout = timeout
        self._extra_config = extra_config or {}
        self._poll_interval = self._positive_float(
            self._extra_config.get("poll_interval_seconds", _DEFAULT_POLL_INTERVAL),
            "poll_interval_seconds",
        )
        self._tier = self._configured_choice("tier", _TASK_TIERS)
        self._ocr_mode = self._configured_choice(
            "ocr_mode", _OCR_MODES, default="auto"
        )

    @staticmethod
    def _normalize_base_url(api_url: str) -> str:
        base = (api_url or "").strip().rstrip("/")
        if base.endswith("/v1"):
            return base[:-3].rstrip("/")
        for endpoint in ("/v1/tasks", "/v1/file_parse"):
            if base.endswith(endpoint):
                base = base[: -len(endpoint)]
                break
        return base

    def _configured_choice(
        self,
        key: str,
        choices: frozenset[str],
        default: str | None = None,
    ) -> str | None:
        value = self._extra_config.get(key, default)
        if value is None or str(value).strip() == "":
            return default
        value = str(value).strip()
        if value not in choices:
            raise ValueError(
                f"AnyOCR {key} 必须是 {sorted(choices)} 之一，实际为 {value!r}"
            )
        return value

    @staticmethod
    def _positive_float(value: object, name: str) -> float:
        try:
            parsed = float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"AnyOCR {name} 必须是正数，实际为 {value!r}") from exc
        if parsed <= 0:
            raise ValueError(f"AnyOCR {name} 必须是正数，实际为 {value!r}")
        return parsed

    @property
    def name(self) -> str:
        return "anyocr"

    def is_available(self) -> bool:
        return bool(self._base_url)

    def _headers(self) -> dict[str, str]:
        headers: dict[str, str] = {}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        return headers

    def _url(self, path: str) -> str:
        return f"{self._base_url}{path}"

    async def recognize(self, file_path: str, page_range: str = "") -> OCRResult:
        filename = os.path.basename(file_path)
        timeout = float(self._timeout or self.capability.recommended_timeout)
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(
                timeout,
                connect=min(timeout, 30.0),
                read=timeout,
                write=timeout,
                pool=timeout,
            )
        ) as client:
            task = await self._create_task(
                client, file_path, filename, page_range=page_range
            )
            task_id = task.get("task_id")
            if not isinstance(task_id, str) or not task_id:
                raise self._format_error("创建 Task 响应缺少 task_id", task)

            result = await self._wait_for_task(client, task_id)
            return await self._adapt_result(client, result, task_id)

    async def _create_task(
        self,
        client: httpx.AsyncClient,
        file_path: str,
        filename: str,
        *,
        page_range: str = "",
    ) -> dict[str, Any]:
        with open(file_path, "rb") as source:
            response = await client.post(
                self._url("/v1/tasks"),
                params=self._task_params(page_range=page_range),
                files={"files": (filename, source)},
                headers=self._headers(),
            )
        return self._require_json(response, "创建 Task")

    def _task_params(
        self, *, page_range: str = ""
    ) -> dict[str, str | list[str]]:
        params: dict[str, str | list[str]] = {
            "ocr_mode": self._ocr_mode or "auto",
            "output_formats": ["markdown"],
        }
        if self._tier:
            params["tier"] = self._tier
        if page_range:
            params["page_range"] = page_range
        return params

    async def _wait_for_task(
        self, client: httpx.AsyncClient, task_id: str
    ) -> dict[str, Any]:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + self._timeout
        interval = max(self._poll_interval, 0.05)

        while True:
            response = await client.get(
                self._url(f"/v1/tasks/{task_id}"),
                headers=self._headers(),
            )
            task = self._require_json(response, f"查询 Task {task_id}")
            status = task.get("status")
            if status not in {"queued", "running"} | _TERMINAL_TASK_STATUSES:
                raise self._format_error(
                    f"Task {task_id} 返回未知状态 {status!r}", task
                )
            if status in _TERMINAL_TASK_STATUSES:
                return await self._load_result(client, task)

            remaining = deadline - loop.time()
            if remaining <= 0:
                raise AnyOCRError(
                    f"AnyOCR Task {task_id} 在 {self._timeout:.0f}s 内未完成"
                )
            await asyncio.sleep(min(interval, remaining))
            interval = min(interval * 1.5, _MAX_POLL_INTERVAL)

    async def _load_result(
        self, client: httpx.AsyncClient, task: dict[str, Any]
    ) -> dict[str, Any]:
        status = task.get("status")
        if status == "failed":
            raise AnyOCRError(self._task_failure(task, "Task 失败"))
        if status == "canceled":
            raise AnyOCRError(self._task_failure(task, "Task 已取消"))

        response = await client.get(
            self._url(f"/v1/tasks/{task['task_id']}/result"),
            params={"response_format": "json"},
            headers=self._headers(),
        )
        if response.status_code != 200:
            raise AnyOCRError(
                self._http_failure(response, f"读取 Task {task['task_id']} 结果")
            )
        result = self._require_json(response, "读取 Task 结果")
        if result.get("task_id") != task["task_id"]:
            raise self._format_error(
                f"Task 结果 task_id 不匹配: 期望 {task['task_id']!r}，"
                f"实际 {result.get('task_id')!r}",
                result,
            )
        result_status = result.get("status")
        if result_status not in {"completed", "partial"}:
            raise AnyOCRError(self._task_failure(result, f"Task 状态为 {result_status!r}"))
        return result

    async def _download_markdown(
        self, client: httpx.AsyncClient, file_id: str
    ) -> str:
        url = self._url(f"/v1/files/{file_id}/content")
        api_origin = self._origin(self._base_url)
        response = await client.get(url, headers=self._headers())
        if response.status_code == 302:
            location = response.headers.get("location")
            if not location:
                raise AnyOCRError(f"下载 Markdown {file_id} 重定向缺少 Location")
            url = urljoin(url, location)
            headers = self._headers() if self._origin(url) == api_origin else {}
            response = await client.get(url, headers=headers)
        if response.status_code != 200:
            raise AnyOCRError(self._http_failure(response, f"下载 Markdown {file_id}"))
        return response.text

    @staticmethod
    def _origin(url: str) -> tuple[str, str, int]:
        parsed = urlsplit(url)
        port = parsed.port or (443 if parsed.scheme == "https" else 80)
        return parsed.scheme.lower(), (parsed.hostname or "").lower(), port

    async def _adapt_result(
        self,
        client: httpx.AsyncClient,
        result: dict[str, Any],
        expected_task_id: str,
    ) -> OCRResult:
        if result.get("task_id") != expected_task_id:
            raise self._format_error(
                f"Task 结果 task_id 不匹配: 期望 {expected_task_id!r}，"
                f"实际 {result.get('task_id')!r}",
                result,
            )
        files = result.get("files")
        if not isinstance(files, list) or len(files) != 1:
            raise self._format_error(
                "单文件 Task 结果应恰好包含一个 files 条目", result
            )

        entry = files[0]
        if not isinstance(entry, dict) or not isinstance(entry.get("name"), str):
            raise self._format_error("Task files 条目不是对象", result)
        if entry.get("status") not in _TERMINAL_FILE_STATUSES:
            raise self._format_error(
                f"Task 文件状态未终结: {entry.get('status')!r}", result
            )
        if entry.get("status") == "failed":
            raise AnyOCRError(self._task_failure(entry, "Task 文件失败"))

        markdown = self._markdown_from_content(entry.get("content"))
        if markdown is None:
            output_files = entry.get("output_files")
            markdown_ref = (
                output_files.get("markdown") if isinstance(output_files, dict) else None
            )
            if isinstance(markdown_ref, dict) and isinstance(
                markdown_ref.get("file_id"), str
            ) and markdown_ref["file_id"]:
                markdown = await self._download_markdown(
                    client, markdown_ref["file_id"]
                )
            else:
                raise self._format_error(
                    "Task 文件结果既缺少 content.markdown，也缺少 "
                    "output_files.markdown.file_id",
                    result,
                )

        return OCRResult(
            full_text=markdown,
            pages=(
                [PageOCRResult(page_num=1, blocks=[], full_text=markdown)]
                if markdown
                else []
            ),
            avg_confidence=1.0 if markdown else 0.0,
            provider_name=self.name,
            metadata={
                "task_id": result.get("task_id"),
                "tier": self._tier,
                "file_effective_tier": entry.get("effective_tier"),
            },
        )

    @staticmethod
    def _markdown_from_content(content: Any) -> str | None:
        if not isinstance(content, dict):
            return None
        markdown = content.get("markdown")
        if isinstance(markdown, str):
            return markdown
        if isinstance(markdown, dict):
            value = markdown.get("content")
            if isinstance(value, str):
                return value
        return None

    def _require_json(self, response: httpx.Response, operation: str) -> dict[str, Any]:
        if response.status_code < 200 or response.status_code >= 300:
            raise AnyOCRError(self._http_failure(response, operation))
        try:
            payload = response.json()
        except ValueError as exc:
            raise self._format_error(
                f"{operation} 响应不是合法 JSON", response.text
            ) from exc
        if not isinstance(payload, dict):
            raise self._format_error(
                f"{operation} 响应顶层应为对象，实际为 {type(payload).__name__}", payload
            )
        return payload

    def _http_failure(self, response: httpx.Response, operation: str) -> str:
        detail = ""
        try:
            payload = response.json()
            error = (
                payload.get("error", payload) if isinstance(payload, dict) else None
            )
            if isinstance(error, dict):
                code = error.get("code")
                message = error.get("message")
                detail = ": ".join(str(part) for part in (code, message) if part)
        except ValueError:
            pass
        if not detail:
            detail = response.text[:300]
        return f"{operation} 失败 (HTTP {response.status_code}): {detail}"

    @staticmethod
    def _task_failure(task: dict[str, Any], fallback: str) -> str:
        files = task.get("files")
        if isinstance(files, list):
            for entry in files:
                if isinstance(entry, dict) and isinstance(entry.get("error"), dict):
                    detail = AnyOCRProvider._error_detail(entry["error"])
                    if detail:
                        return f"{fallback}: {detail}"
        error = task.get("error")
        if isinstance(error, dict):
            detail = AnyOCRProvider._error_detail(error)
            if detail:
                return f"{fallback}: {detail}"
        return fallback

    @staticmethod
    def _error_detail(error: dict[str, Any]) -> str:
        return ": ".join(
            str(part) for part in (error.get("code"), error.get("message")) if part
        )

    def _format_error(self, reason: str, sample: object) -> OCRResponseFormatError:
        return OCRResponseFormatError(
            provider=self.name,
            endpoint=self._url("/v1/tasks"),
            reason=reason,
            sample=sample,
        )
