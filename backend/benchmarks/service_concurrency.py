"""Load-test an Embedding or OCR HTTP service without Artoo-side throttles.

Examples:
    python -m benchmarks.service_concurrency embed \
      --url http://10.30.1.4:8902/v1/embeddings \
      --model BAAI/bge-m3 --api-key-env EMBED_API_KEY \
      --batch-size 32 --requests 100 --concurrency 1,2,4,8,16

    python -m benchmarks.service_concurrency ocr \
      --provider mineru --url http://10.30.1.3:8000/file_parse \
      --file sample.pdf --requests 30 --concurrency 1,2,4,8
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import mimetypes
import os
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import httpx


@dataclass
class Sample:
    status: int | None
    latency_ms: float
    error: str | None = None


def _parse_levels(raw: str) -> list[int]:
    levels = sorted({int(part.strip()) for part in raw.split(",") if part.strip()})
    if not levels or levels[0] < 1:
        raise argparse.ArgumentTypeError("concurrency levels must be positive")
    return levels


def _parse_forms(values: list[str]) -> dict[str, str]:
    forms: dict[str, str] = {}
    for value in values:
        key, sep, item = value.partition("=")
        if not sep or not key:
            raise argparse.ArgumentTypeError(f"invalid form field: {value!r}")
        forms[key] = item
    return forms


def _percentile(values: list[float], percentile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = max(0, math.ceil(percentile * len(ordered)) - 1)
    return ordered[index]


def _summary(samples: list[Sample], duration_s: float) -> dict:
    ok = [s for s in samples if s.error is None]
    latencies = [s.latency_ms for s in ok]
    statuses = Counter(str(s.status) for s in samples if s.status is not None)
    errors = Counter(s.error for s in samples if s.error)
    return {
        "requests": len(samples),
        "ok": len(ok),
        "failed": len(samples) - len(ok),
        "success_rate": len(ok) / len(samples) if samples else 0.0,
        "status_codes": dict(statuses),
        "error_types": dict(errors),
        "throughput_rps": len(samples) / duration_s if duration_s > 0 else 0.0,
        "p50_ms": round(_percentile(latencies, 0.50), 1),
        "p95_ms": round(_percentile(latencies, 0.95), 1),
        "p99_ms": round(_percentile(latencies, 0.99), 1),
        "max_ms": round(max(latencies), 1) if latencies else 0.0,
    }


def _tuning_recommendation(
    results: list[dict],
    *,
    max_error_rate: float,
    max_p95_ms: float | None,
) -> int:
    stable = []
    for result in results:
        if result["summary"]["success_rate"] < 1.0 - max_error_rate:
            continue
        if max_p95_ms is not None and result["summary"]["p95_ms"] > max_p95_ms:
            continue
        stable.append(result["concurrency"])
    return max(stable, default=0)


def _headers(api_key: str, extra_headers: list[str]) -> dict[str, str]:
    headers: dict[str, str] = {}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    for raw in extra_headers:
        key, sep, value = raw.partition(":")
        if not sep or not key.strip():
            raise ValueError(f"invalid header: {raw!r}")
        headers[key.strip()] = value.strip()
    return headers


async def _embedding_request(
    client: httpx.AsyncClient,
    *,
    url: str,
    model: str,
    batch_size: int,
    text_chars: int,
    headers: dict[str, str],
) -> Sample:
    started = time.perf_counter()
    text = ("Artoo service concurrency benchmark. " * (text_chars // 36 + 1))[
        :text_chars
    ]
    try:
        response = await client.post(
            url,
            headers=headers,
            json={
                "input": [text] * batch_size,
                "model": model,
                "encoding_format": "float",
            },
        )
        response.raise_for_status()
        data = response.json()
        if not isinstance(data.get("data"), list):
            raise ValueError("response JSON has no data list")
        return Sample(
            status=response.status_code,
            latency_ms=(time.perf_counter() - started) * 1000,
        )
    except Exception as exc:  # noqa: BLE001 - benchmark records failures
        status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
        return Sample(
            status=status,
            latency_ms=(time.perf_counter() - started) * 1000,
            error=type(exc).__name__,
        )


async def _ocr_request(
    client: httpx.AsyncClient,
    *,
    url: str,
    file_path: Path,
    file_field: str,
    form: dict[str, str],
    headers: dict[str, str],
) -> Sample:
    started = time.perf_counter()
    try:
        content_type = mimetypes.guess_type(file_path.name)[0] or "application/octet-stream"
        with file_path.open("rb") as handle:
            response = await client.post(
                url,
                headers=headers,
                data=form or None,
                files={
                    file_field: (
                        file_path.name,
                        handle,
                        content_type,
                    )
                },
            )
        response.raise_for_status()
        response.json()
        return Sample(
            status=response.status_code,
            latency_ms=(time.perf_counter() - started) * 1000,
        )
    except Exception as exc:  # noqa: BLE001 - benchmark records failures
        status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
        return Sample(
            status=status,
            latency_ms=(time.perf_counter() - started) * 1000,
            error=type(exc).__name__,
        )


async def _run_level(
    *,
    client: httpx.AsyncClient,
    concurrency: int,
    requests: int,
    request_factory,
) -> list[Sample]:
    semaphore = asyncio.Semaphore(concurrency)

    async def one() -> Sample:
        async with semaphore:
            return await request_factory()

    started = time.perf_counter()
    samples = await asyncio.gather(*(one() for _ in range(requests)))
    duration = time.perf_counter() - started
    return samples, duration


def _print_result(result: dict) -> None:
    summary = result["summary"]
    print(
        f"c={result['concurrency']:>3} "
        f"ok={summary['ok']:>4}/{summary['requests']:<4} "
        f"err={summary['failed']:>3} "
        f"429={summary['status_codes'].get('429', 0):>3} "
        f"p50={summary['p50_ms']:>8.1f}ms "
        f"p95={summary['p95_ms']:>8.1f}ms "
        f"p99={summary['p99_ms']:>8.1f}ms "
        f"rps={summary['throughput_rps']:>7.2f} "
        f"stable={'yes' if result['stable'] else 'no'}"
    )
    if summary["error_types"]:
        print(f"     errors: {summary['error_types']}")


async def _run(args: argparse.Namespace, api_key: str) -> int:
    levels = _parse_levels(args.concurrency)
    headers = _headers(api_key, args.header)
    timeout = httpx.Timeout(args.timeout)
    limits = httpx.Limits(
        max_connections=max(levels),
        max_keepalive_connections=max(levels),
    )

    if args.mode == "ocr":
        path = Path(args.file)
        if not path.is_file():
            raise SystemExit(f"OCR input file not found: {path}")
        file_field = "files" if args.provider == "mineru" else "file"
        form = _parse_forms(args.form)
        if args.provider == "mineru":
            form = {
                "backend": "pipeline",
                "lang_list": "ch",
                "return_md_content": "true",
                **form,
            }

        def request_factory():
            return _ocr_request(
                client,
                url=args.url,
                file_path=path,
                file_field=file_field,
                form=form,
                headers=headers,
            )

    else:
        def request_factory():
            return _embedding_request(
                client,
                url=args.url,
                model=args.model,
                batch_size=args.batch_size,
                text_chars=args.text_chars,
                headers=headers,
            )

    async with httpx.AsyncClient(
        timeout=timeout,
        limits=limits,
        verify=not args.insecure,
        trust_env=args.trust_env,
    ) as client:
        if args.warmup > 0:
            for _ in range(args.warmup):
                await request_factory()

        results = []
        print(
            f"mode={args.mode} url={args.url} requests_per_level={args.requests} "
            f"levels={levels}"
        )
        for concurrency in levels:
            samples, duration = await _run_level(
                client=client,
                concurrency=concurrency,
                requests=args.requests,
                request_factory=request_factory,
            )
            summary = _summary(samples, duration)
            stable = summary["success_rate"] >= 1.0 - args.max_error_rate
            if args.max_p95_ms is not None:
                stable = stable and summary["p95_ms"] <= args.max_p95_ms
            result = {
                "concurrency": concurrency,
                "stable": stable,
                "summary": summary,
            }
            results.append(result)
            _print_result(result)

    safe = _tuning_recommendation(
        results,
        max_error_rate=args.max_error_rate,
        max_p95_ms=args.max_p95_ms,
    )
    recommended = int(safe * 0.75) if safe else 0
    print(f"SAFE_CONCURRENCY={safe}")
    print(f"RECOMMENDED_CONFIG={recommended}")

    output = {
        "mode": args.mode,
        "url": args.url,
        "requests_per_level": args.requests,
        "max_error_rate": args.max_error_rate,
        "max_p95_ms": args.max_p95_ms,
        "safe_concurrency": safe,
        "recommended_config": recommended,
        "results": results,
    }
    if args.output:
        Path(args.output).write_text(
            json.dumps(output, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Measure Embedding/OCR service concurrency outside Artoo throttles",
    )
    subparsers = parser.add_subparsers(dest="mode", required=True)

    def common(sub):
        sub.add_argument("--url", required=True, help="full service endpoint URL")
        sub.add_argument("--api-key", default="", help="prefer --api-key-env")
        sub.add_argument("--api-key-env", default="", help="environment variable name")
        sub.add_argument("--header", action="append", default=[], help='extra "Name: value"')
        sub.add_argument("--requests", type=int, default=100, help="requests per level")
        sub.add_argument("--concurrency", default="1,2,4,8")
        sub.add_argument("--warmup", type=int, default=2)
        sub.add_argument("--timeout", type=float, default=120.0)
        sub.add_argument("--max-error-rate", type=float, default=0.01)
        sub.add_argument("--max-p95-ms", type=float, default=None)
        sub.add_argument("--insecure", action="store_true")
        sub.add_argument("--trust-env", action="store_true")
        sub.add_argument("--output", default="", help="optional JSON result path")

    embed = subparsers.add_parser("embed", help="OpenAI-compatible embedding endpoint")
    common(embed)
    embed.add_argument("--model", required=True)
    embed.add_argument("--batch-size", type=int, default=32)
    embed.add_argument("--text-chars", type=int, default=1000)

    ocr = subparsers.add_parser("ocr", help="multipart OCR endpoint")
    common(ocr)
    ocr.add_argument("--provider", choices=("paddle", "mineru", "vl", "generic"), default="generic")
    ocr.add_argument("--file", required=True)
    ocr.add_argument("--form", action="append", default=[], help='extra "key=value"')
    return parser


def main() -> int:
    args = build_parser().parse_args()
    api_key = args.api_key
    if args.api_key_env:
        api_key = os.environ.get(args.api_key_env, "")
        if not api_key:
            raise SystemExit(f"environment variable is empty: {args.api_key_env}")
    if args.requests < 1:
        raise SystemExit("--requests must be positive")
    return asyncio.run(_run(args, api_key))


if __name__ == "__main__":
    raise SystemExit(main())
