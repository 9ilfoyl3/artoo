"""Secure download, discovery, and parsing of Agent Skills packages."""

from __future__ import annotations

import asyncio
import hashlib
import io
import ipaddress
import mimetypes
import re
import socket
import stat
import zipfile
from dataclasses import dataclass
from urllib.parse import quote, unquote, urljoin, urlparse

import httpx

from app.agent.skills.loader import (
    MAX_PACKAGE_BYTES,
    MAX_RESOURCE_BYTES,
    SkillResource,
)
from app.agent.skills.standard import (
    ParsedSkillMarkdown,
    package_hash,
    parse_skill_markdown,
    render_skill_markdown,
)

MAX_SKILL_FILES = 200
MAX_ARCHIVE_FILES = 5000
MAX_ARCHIVE_UNCOMPRESSED_BYTES = 100 * 1024 * 1024
MAX_REDIRECTS = 5
FETCH_TIMEOUT_SECONDS = 20.0
_GITHUB_NAME = re.compile(r"^[A-Za-z0-9_.-]+$")


class SkillImportError(ValueError):
    """The remote skill cannot be safely fetched or interpreted."""


class SkillImportConflictError(SkillImportError):
    """The remote archive changed between preview and import."""


@dataclass
class ImportedSkillPackage:
    metadata: ParsedSkillMarkdown
    resources: list[SkillResource]
    package_hash: str


@dataclass
class SkillPackagePreview:
    path: str
    metadata: ParsedSkillMarkdown | None
    resource_count: int
    error: str | None = None


@dataclass
class SkillCollectionPreview:
    source_url: str
    resolved_url: str
    archive_sha256: str
    packages: list[SkillPackagePreview]


@dataclass
class ExtractedSkillCandidate:
    path: str
    package: ImportedSkillPackage | None
    error: str | None = None


@dataclass
class ExtractedSkillCollection:
    archive_sha256: str
    packages: list[ExtractedSkillCandidate]


@dataclass
class _FetchedSource:
    raw: bytes
    content_type: str
    resolved_url: str
    target_prefix: str | None


@dataclass
class _ZipDescriptor:
    path: str
    archive_root: str
    skill_file: str


def _validate_remote_url(url: str) -> str:
    value = (url or "").strip()
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"}:
        raise SkillImportError("技能链接仅支持 http / https")
    if not parsed.hostname or parsed.username or parsed.password:
        raise SkillImportError("技能链接格式不正确")
    if parsed.port not in {None, 80, 443}:
        raise SkillImportError("技能链接仅支持标准 HTTP(S) 端口")
    return value


async def _validate_public_target(url: str) -> None:
    parsed = urlparse(url)
    host = parsed.hostname
    if not host:
        raise SkillImportError("技能链接缺少主机名")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    try:
        addresses = await asyncio.to_thread(
            socket.getaddrinfo,
            host,
            port,
            type=socket.SOCK_STREAM,
        )
    except OSError as exc:
        raise SkillImportError("无法解析技能链接域名") from exc
    if not addresses:
        raise SkillImportError("无法解析技能链接域名")
    for address in addresses:
        ip = ipaddress.ip_address(address[4][0])
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
        ):
            raise SkillImportError("禁止从内网、回环或保留地址下载技能")


async def _read_limited(response: httpx.Response) -> bytes:
    content_length = response.headers.get("content-length")
    if content_length:
        try:
            if int(content_length) > MAX_RESOURCE_BYTES:
                raise SkillImportError("技能包超过 10 MB 下载上限")
        except ValueError:
            pass
    chunks: list[bytes] = []
    total = 0
    async for chunk in response.aiter_bytes():
        total += len(chunk)
        if total > MAX_RESOURCE_BYTES:
            raise SkillImportError("技能包超过 10 MB 下载上限")
        chunks.append(chunk)
    return b"".join(chunks)


async def fetch_skill_payload(url: str) -> tuple[bytes, str, str]:
    current = _validate_remote_url(url)
    headers = {
        "User-Agent": "Artoo-Skill-Importer/1.0",
        "Accept": "application/zip,text/markdown,text/plain,application/octet-stream",
    }
    try:
        async with httpx.AsyncClient(
            timeout=FETCH_TIMEOUT_SECONDS,
            follow_redirects=False,
            headers=headers,
        ) as client:
            for _ in range(MAX_REDIRECTS + 1):
                await _validate_public_target(current)
                async with client.stream("GET", current) as response:
                    if response.status_code in {301, 302, 303, 307, 308}:
                        location = response.headers.get("location")
                        if not location:
                            raise SkillImportError("技能链接跳转缺少目标地址")
                        current = _validate_remote_url(urljoin(current, location))
                        continue
                    if response.status_code >= 400:
                        raise SkillImportError(
                            f"下载技能失败，目标返回状态码 {response.status_code}"
                        )
                    return (
                        await _read_limited(response),
                        response.headers.get("content-type", "").lower(),
                        current,
                    )
    except SkillImportError:
        raise
    except httpx.TimeoutException as exc:
        raise SkillImportError("下载技能超时") from exc
    except httpx.HTTPError as exc:
        raise SkillImportError(f"下载技能失败：{exc}") from exc
    raise SkillImportError("技能链接跳转次数过多")


def _normalize_target_prefix(value: str) -> str:
    raw = unquote(value or "").replace("\\", "/").strip("/")
    if not raw:
        return ""
    parts = raw.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise SkillImportError("技能目录路径不安全")
    return "/".join(parts)


def _github_tree_archive_candidates(url: str) -> tuple[list[str], str] | None:
    parsed = urlparse(_validate_remote_url(url))
    if (parsed.hostname or "").lower() not in {"github.com", "www.github.com"}:
        return None
    parts = [unquote(part) for part in parsed.path.split("/") if part]
    if len(parts) < 4 or parts[2] != "tree":
        return None
    owner, repo, ref = parts[0], parts[1], parts[3]
    if not _GITHUB_NAME.fullmatch(owner) or not _GITHUB_NAME.fullmatch(repo):
        raise SkillImportError("GitHub 仓库地址格式不正确")
    target_prefix = _normalize_target_prefix("/".join(parts[4:]))
    encoded_ref = quote(ref, safe="")
    encoded_owner = quote(owner, safe="")
    encoded_repo = quote(repo, safe="")
    base = f"https://codeload.github.com/{encoded_owner}/{encoded_repo}/zip"
    return (
        [
            f"{base}/refs/heads/{encoded_ref}",
            f"{base}/refs/tags/{encoded_ref}",
            f"{base}/{encoded_ref}",
        ],
        target_prefix,
    )


async def _fetch_skill_source(url: str) -> _FetchedSource:
    github = _github_tree_archive_candidates(url)
    if github is None:
        raw, content_type, final_url = await fetch_skill_payload(url)
        return _FetchedSource(raw, content_type, final_url, None)
    candidates, target_prefix = github
    last_error: SkillImportError | None = None
    for archive_url in candidates:
        try:
            raw, content_type, final_url = await fetch_skill_payload(archive_url)
            return _FetchedSource(raw, content_type, final_url, target_prefix)
        except SkillImportError as exc:
            last_error = exc
            if "状态码 404" not in str(exc):
                raise
    raise last_error or SkillImportError("无法下载 GitHub 技能目录")


def _normalize_archive_path(value: str) -> str:
    path = value.replace("\\", "/")
    if not path or path.startswith("/") or "\x00" in path:
        raise SkillImportError("技能包包含不安全的绝对路径或空路径")
    parts = path.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise SkillImportError("技能包包含不安全的相对路径")
    return "/".join(parts)


def _is_symlink(info: zipfile.ZipInfo) -> bool:
    return stat.S_ISLNK(info.external_attr >> 16)


def _resource_content_type(path: str, content: bytes) -> str:
    guessed, _ = mimetypes.guess_type(path)
    if guessed:
        return guessed
    if content.startswith(b"#!"):
        return "text/x-shellscript"
    return "application/octet-stream"


def _open_zip(raw: bytes) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(io.BytesIO(raw))
    except (zipfile.BadZipFile, OSError) as exc:
        raise SkillImportError("下载内容不是有效的 ZIP 技能包") from exc


def _validated_zip_entries(
    archive: zipfile.ZipFile,
) -> dict[str, zipfile.ZipInfo]:
    entries: dict[str, zipfile.ZipInfo] = {}
    file_count = 0
    total_size = 0
    for info in archive.infolist():
        if info.is_dir():
            continue
        file_count += 1
        if file_count > MAX_ARCHIVE_FILES:
            raise SkillImportError("技能归档内文件数量过多")
        if info.flag_bits & 0x1:
            raise SkillImportError("不支持加密的 ZIP 技能包")
        normalized = _normalize_archive_path(info.filename)
        if normalized in entries:
            raise SkillImportError(f"技能包包含重复路径：{normalized}")
        if _is_symlink(info):
            raise SkillImportError("技能包不允许包含符号链接")
        if len(info.filename.encode("utf-8")) > 500:
            raise SkillImportError("技能包内文件路径过长")
        total_size += info.file_size
        if total_size > MAX_ARCHIVE_UNCOMPRESSED_BYTES:
            raise SkillImportError("技能归档解压大小超过 100 MB 上限")
        entries[normalized] = info
    return entries


def _zip_top_level(entries: dict[str, zipfile.ZipInfo]) -> str:
    first_parts = {path.split("/", 1)[0] for path in entries if "/" in path}
    if len(first_parts) == 1 and all("/" in path for path in entries):
        return next(iter(first_parts))
    return ""


def _relative_to_top(path: str, top_level: str) -> str:
    if top_level and path.startswith(top_level + "/"):
        return path[len(top_level) + 1 :]
    return path


def _zip_skill_descriptors(
    entries: dict[str, zipfile.ZipInfo],
    *,
    target_prefix: str | None,
) -> list[_ZipDescriptor]:
    top_level = _zip_top_level(entries)
    target = _normalize_target_prefix(target_prefix or "")
    skill_roots = sorted(
        (
            path[: -len("SKILL.md")].rstrip("/")
            for path in entries
            if path == "SKILL.md" or path.endswith("/SKILL.md")
        ),
        key=lambda value: (value.count("/"), value),
    )
    selected_roots: list[str] = []
    descriptors: list[_ZipDescriptor] = []
    for root in skill_roots:
        if any(
            parent == root or (parent and root.startswith(parent + "/"))
            for parent in selected_roots
        ):
            continue
        relative_root = _relative_to_top(root, top_level)
        if target:
            if relative_root != target and not relative_root.startswith(target + "/"):
                continue
            display_path = relative_root[len(target) :].lstrip("/") or "."
        else:
            display_path = relative_root or "."
        selected_roots.append(root)
        descriptors.append(
            _ZipDescriptor(
                path=display_path,
                archive_root=root,
                skill_file=f"{root}/SKILL.md" if root else "SKILL.md",
            )
        )
    if not descriptors:
        suffix = f"目录 {target} 中" if target else ""
        raise SkillImportError(f"技能归档{suffix}没有找到 SKILL.md")
    return descriptors


def _resource_infos(
    entries: dict[str, zipfile.ZipInfo],
    descriptor: _ZipDescriptor,
) -> list[tuple[str, zipfile.ZipInfo]]:
    resources: list[tuple[str, zipfile.ZipInfo]] = []
    total = 0
    root = descriptor.archive_root
    nested_roots = [
        path[: -len("SKILL.md")].rstrip("/")
        for path in entries
        if path != descriptor.skill_file
        and (path == "SKILL.md" or path.endswith("/SKILL.md"))
        and (not root or path.startswith(root + "/"))
    ]
    for path, info in entries.items():
        if path == descriptor.skill_file:
            continue
        if root and not path.startswith(root + "/"):
            continue
        if any(other and path.startswith(other + "/") for other in nested_roots):
            continue
        relative = path[len(root) + 1 :] if root else path
        if info.file_size > MAX_RESOURCE_BYTES:
            raise SkillImportError(f"技能资源超过 10 MB 上限：{relative}")
        total += info.file_size
        if total > MAX_PACKAGE_BYTES:
            raise SkillImportError("技能包解压大小超过 20 MB 上限")
        resources.append((relative, info))
        if len(resources) > MAX_SKILL_FILES:
            raise SkillImportError("单个技能包内资源文件数量过多")
    return resources


def _parse_zip_candidate(
    archive: zipfile.ZipFile,
    entries: dict[str, zipfile.ZipInfo],
    descriptor: _ZipDescriptor,
) -> ImportedSkillPackage:
    try:
        skill_bytes = archive.read(descriptor.skill_file)
    except (KeyError, RuntimeError, zipfile.BadZipFile) as exc:
        raise SkillImportError("读取 SKILL.md 失败") from exc
    metadata = parse_skill_markdown(skill_bytes)
    resources: list[SkillResource] = []
    actual_total = 0
    for relative, info in _resource_infos(entries, descriptor):
        try:
            content = archive.read(info)
        except (RuntimeError, zipfile.BadZipFile) as exc:
            raise SkillImportError(f"读取技能资源失败：{relative}") from exc
        if len(content) > MAX_RESOURCE_BYTES:
            raise SkillImportError(f"技能资源超过 10 MB 上限：{relative}")
        actual_total += len(content)
        if actual_total > MAX_PACKAGE_BYTES:
            raise SkillImportError("技能包解压大小超过 20 MB 上限")
        resources.append(
            SkillResource(
                path=relative,
                size=len(content),
                executable=bool((info.external_attr >> 16) & 0o111),
                content_type=_resource_content_type(relative, content),
                content=content,
            )
        )
    rendered = render_skill_markdown(
        slug=metadata.slug,
        description=metadata.description,
        instructions=metadata.instructions,
        manifest=metadata.manifest,
        disable_model_invocation=metadata.disable_model_invocation,
    )
    return ImportedSkillPackage(
        metadata=metadata,
        resources=resources,
        package_hash=package_hash(
            rendered,
            [(resource.path, resource.content or b"") for resource in resources],
        ),
    )


def _parse_markdown_package(raw: bytes) -> ImportedSkillPackage:
    metadata = parse_skill_markdown(raw)
    rendered = render_skill_markdown(
        slug=metadata.slug,
        description=metadata.description,
        instructions=metadata.instructions,
        manifest=metadata.manifest,
        disable_model_invocation=metadata.disable_model_invocation,
    )
    return ImportedSkillPackage(
        metadata=metadata,
        resources=[],
        package_hash=package_hash(rendered, []),
    )


def _is_zip(raw: bytes, content_type: str) -> bool:
    return raw.startswith(b"PK\x03\x04") or "zip" in content_type


def _validate_markdown_response(raw: bytes, content_type: str, url: str) -> None:
    url_path = urlparse(url).path.lower()
    if (
        "text/html" in content_type
        or (b"<html" in raw[:1024].lower() and not url_path.endswith(".md"))
    ):
        raise SkillImportError("链接返回的是网页而不是技能包或 SKILL.md")
    if len(raw) > MAX_RESOURCE_BYTES:
        raise SkillImportError("SKILL.md 超过 10 MB 上限")


def _preview_from_source(source: _FetchedSource) -> SkillCollectionPreview:
    digest = hashlib.sha256(source.raw).hexdigest()
    if _is_zip(source.raw, source.content_type):
        with _open_zip(source.raw) as archive:
            entries = _validated_zip_entries(archive)
            descriptors = _zip_skill_descriptors(
                entries,
                target_prefix=source.target_prefix,
            )
            previews: list[SkillPackagePreview] = []
            for descriptor in descriptors:
                try:
                    package = _parse_zip_candidate(archive, entries, descriptor)
                    previews.append(
                        SkillPackagePreview(
                            path=descriptor.path,
                            metadata=package.metadata,
                            resource_count=len(package.resources),
                        )
                    )
                except (SkillImportError, ValueError) as exc:
                    previews.append(
                        SkillPackagePreview(
                            path=descriptor.path,
                            metadata=None,
                            resource_count=0,
                            error=str(exc),
                        )
                    )
        return SkillCollectionPreview(
            source_url="",
            resolved_url=source.resolved_url,
            archive_sha256=digest,
            packages=previews,
        )
    _validate_markdown_response(source.raw, source.content_type, source.resolved_url)
    try:
        package = _parse_markdown_package(source.raw)
        item = SkillPackagePreview(".", package.metadata, 0)
    except (SkillImportError, ValueError) as exc:
        item = SkillPackagePreview(".", None, 0, str(exc))
    return SkillCollectionPreview("", source.resolved_url, digest, [item])


def _normalize_selection_path(value: str) -> str:
    path = (value or "").strip().replace("\\", "/").strip("/")
    return "." if not path or path == "." else path


def _extract_from_source(
    source: _FetchedSource,
    selected_paths: list[str],
) -> ExtractedSkillCollection:
    digest = hashlib.sha256(source.raw).hexdigest()
    selected = [_normalize_selection_path(path) for path in selected_paths]
    if not selected:
        raise SkillImportError("至少选择一个技能")
    if _is_zip(source.raw, source.content_type):
        results: list[ExtractedSkillCandidate] = []
        with _open_zip(source.raw) as archive:
            entries = _validated_zip_entries(archive)
            descriptors = _zip_skill_descriptors(
                entries,
                target_prefix=source.target_prefix,
            )
            by_path = {_normalize_selection_path(item.path): item for item in descriptors}
            by_archive_path = {
                _normalize_selection_path(item.archive_root): item
                for item in descriptors
            }
            for path in selected:
                normalized = _normalize_selection_path(path)
                descriptor = by_path.get(normalized) or by_archive_path.get(normalized)
                if descriptor is None:
                    results.append(
                        ExtractedSkillCandidate(
                            path=path,
                            package=None,
                            error="所选技能不在当前归档中",
                        )
                    )
                    continue
                try:
                    results.append(
                        ExtractedSkillCandidate(
                            path=descriptor.path,
                            package=_parse_zip_candidate(archive, entries, descriptor),
                        )
                    )
                except (SkillImportError, ValueError) as exc:
                    results.append(
                        ExtractedSkillCandidate(
                            path=descriptor.path,
                            package=None,
                            error=str(exc),
                        )
                    )
        return ExtractedSkillCollection(digest, results)
    _validate_markdown_response(source.raw, source.content_type, source.resolved_url)
    if selected != ["."]:
        raise SkillImportError("单个 SKILL.md 链接只能导入一个技能")
    try:
        result = ExtractedSkillCandidate(".", _parse_markdown_package(source.raw))
    except (SkillImportError, ValueError) as exc:
        result = ExtractedSkillCandidate(".", None, str(exc))
    return ExtractedSkillCollection(digest, [result])


async def preview_skill_source(url: str) -> SkillCollectionPreview:
    source = await _fetch_skill_source(url)
    preview = _preview_from_source(source)
    return SkillCollectionPreview(
        source_url=url.strip(),
        resolved_url=preview.resolved_url,
        archive_sha256=preview.archive_sha256,
        packages=preview.packages,
    )


async def extract_skill_source(
    url: str,
    selected_paths: list[str],
    *,
    expected_archive_sha256: str | None = None,
) -> ExtractedSkillCollection:
    source = await _fetch_skill_source(url)
    extracted = _extract_from_source(source, selected_paths)
    if expected_archive_sha256 and extracted.archive_sha256 != expected_archive_sha256:
        raise SkillImportConflictError("技能来源在预览后发生变化，请重新预览")
    return extracted


def parse_import_payload(
    raw: bytes,
    *,
    content_type: str = "",
    final_url: str = "",
    entry_path: str | None = None,
) -> ImportedSkillPackage:
    if not raw:
        raise SkillImportError("下载内容为空")
    source = _FetchedSource(raw, content_type, final_url, None)
    preview = _preview_from_source(source)
    if entry_path:
        selected = [entry_path]
    elif len(preview.packages) == 1:
        selected = [preview.packages[0].path]
    else:
        raise SkillImportError("ZIP 中包含多个技能，请先预览并选择要导入的技能")
    candidate = _extract_from_source(source, selected).packages[0]
    if candidate.package is None:
        raise SkillImportError(candidate.error or "导入技能失败")
    return candidate.package


async def download_skill_package(
    url: str,
    *,
    entry_path: str | None = None,
) -> ImportedSkillPackage:
    source = await _fetch_skill_source(url)
    preview = _preview_from_source(source)
    if entry_path:
        selected = [entry_path]
    elif len(preview.packages) == 1:
        selected = [preview.packages[0].path]
    else:
        raise SkillImportError("该链接包含多个技能，请使用预览并批量导入")
    candidate = _extract_from_source(source, selected).packages[0]
    if candidate.package is None:
        raise SkillImportError(candidate.error or "导入技能失败")
    return candidate.package
