#!/usr/bin/env python3
"""Measure real first-bash latency for cold, derived-image and prewarmed AIO runs."""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import tempfile
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.docker_runtime import DockerRuntime
from app.manager import SandboxConfig, SandboxManager


DOCX_COMMAND = """python3 - <<'PY'
from docx import Document
from pathlib import Path
p = Path("../outputs/prewarm-benchmark.docx")
p.parent.mkdir(parents=True, exist_ok=True)
d = Document()
d.add_heading("Prewarm Benchmark", 1)
d.add_paragraph("Generated inside the real AIO sandbox")
d.save(p)
print("docx-ok")
PY"""


def _manager(root: Path, image: str, prefix: str) -> SandboxManager:
    return SandboxManager(
        runtime=DockerRuntime(container_prefix=prefix),
        root=root,
        image=image,
        config=SandboxConfig(idle_ttl_seconds=0, reap_interval_seconds=3600),
    )


def _cleanup(manager: SandboxManager) -> None:
    for state in list(manager.owners.values()):
        manager.runtime.remove(state.container_id)
    manager.owners.clear()


def _exec(manager: SandboxManager, owner: str) -> tuple[float, int]:
    started = time.perf_counter()
    result = manager.exec("bench-tenant", owner, "bench-session", DOCX_COMMAND, timeout=180)
    elapsed_ms = (time.perf_counter() - started) * 1000
    if result.exit_code != 0:
        raise RuntimeError(f"benchmark command failed: exit={result.exit_code}")
    return elapsed_ms, result.exit_code


def _one_trial(official: str, derived: str, trial: int) -> dict[str, float]:
    suffix = f"{trial}-{uuid.uuid4().hex[:8]}"
    with tempfile.TemporaryDirectory(prefix="artoo-prewarm-bench-") as tmp:
        root = Path(tmp)

        official_mgr = _manager(root / "official", official, f"artoo-bench-official-{suffix}")
        official_cold_ms, _ = _exec(official_mgr, f"official-{suffix}")
        _cleanup(official_mgr)

        derived_mgr = _manager(root / "derived", derived, f"artoo-bench-derived-{suffix}")
        derived_cold_ms, _ = _exec(derived_mgr, f"derived-{suffix}")
        _cleanup(derived_mgr)

        warm_mgr = _manager(root / "warm", derived, f"artoo-bench-warm-{suffix}")
        owner = f"warm-{suffix}"
        started = time.perf_counter()
        warm_mgr.warm("bench-tenant", owner, "bench-session")
        warm_ms = (time.perf_counter() - started) * 1000
        first_bash_ms, _ = _exec(warm_mgr, owner)
        _cleanup(warm_mgr)

    return {
        "official_cold_first_bash_ms": official_cold_ms,
        "derived_cold_first_bash_ms": derived_cold_ms,
        "derived_warm_ms": warm_ms,
        "derived_prewarmed_first_bash_ms": first_bash_ms,
        "derived_no_overlap_total_ms": warm_ms + first_bash_ms,
    }


def _summary(values: list[float]) -> dict[str, float]:
    return {
        "min": min(values),
        "median": statistics.median(values),
        "max": max(values),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--official-image",
        default="enterprise-public-cn-beijing.cr.volces.com/vefaas-public/all-in-one-sandbox:latest",
    )
    parser.add_argument("--derived-image", default="artoo-aio:latest")
    parser.add_argument("--trials", type=int, default=3)
    args = parser.parse_args()

    trials = [_one_trial(args.official_image, args.derived_image, i) for i in range(args.trials)]
    keys = list(trials[0])
    summary = {
        key: _summary([trial[key] for trial in trials])
        for key in keys
    }
    official_median = summary["official_cold_first_bash_ms"]["median"]
    prewarmed_median = summary["derived_prewarmed_first_bash_ms"]["median"]
    print(json.dumps(
        {
            "trials": trials,
            "summary_ms": summary,
            "prewarmed_vs_official_speedup": (
                official_median / prewarmed_median if prewarmed_median else None
            ),
        },
        ensure_ascii=False,
        indent=2,
    ))


if __name__ == "__main__":
    main()
