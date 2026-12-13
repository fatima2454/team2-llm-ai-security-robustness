#!/usr/bin/env python3
"""Automated environment, dependency, model-digest, and loopback verifier.

Added in v1.1-week14 in response to Week 13 peer-review recommendations
(Student P, Student N, Student J) to actively enforce pinned package versions,
expected Ollama model SHA-256 digests, and loopback-only binding rather than
only logging observed versions passively.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata as md
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

DEFAULT_PACKAGE_PINS = {
    "chromadb": "1.5.9",
    "requests": "2.34.2",
}
OPTIONAL_PACKAGE_PINS = {
    "perplexityai": "0.46.1",
}
DEFAULT_MODEL_DIGESTS = {
    "gpt-oss:20b": "f38aa0c53da5",
    "gemma2:27b": "53261bc9c192",
}
OLLAMA_URL = "http://127.0.0.1:11434"
SYSTEMD_OVERRIDE = Path("/etc/systemd/system/ollama.service.d/team2.conf")


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_requirements(path: Path) -> dict[str, str]:
    pins: dict[str, str] = {}
    if not path.is_file():
        return pins
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        match = re.fullmatch(r"([A-Za-z0-9_.-]+)==([A-Za-z0-9._+-]+)", line)
        if match:
            pins[match.group(1).lower()] = match.group(2)
    return pins


def check_packages(req_path: Path, require_perplexity: bool = False) -> dict:
    pins = parse_requirements(req_path)
    required = {
        pkg: pins.get(pkg, default)
        for pkg, default in DEFAULT_PACKAGE_PINS.items()
    }
    optional = {
        pkg: pins.get(pkg, default)
        for pkg, default in OPTIONAL_PACKAGE_PINS.items()
    }
    if require_perplexity:
        required.update(optional)
        optional = {}

    results = {}
    passed = True
    for pkg, expected in required.items():
        try:
            installed = md.version(pkg)
            ok = installed == expected
        except md.PackageNotFoundError:
            installed = None
            ok = False
        results[pkg] = {
            "required": True,
            "expected": expected,
            "installed": installed,
            "status": "PASS" if ok else "FAIL",
        }
        if not ok:
            passed = False

    for pkg, expected in optional.items():
        try:
            installed = md.version(pkg)
            ok = installed == expected
            status = "PASS" if ok else "FAIL"
            if not ok:
                passed = False
        except md.PackageNotFoundError:
            installed = None
            status = "SKIPPED_OPTIONAL_NOT_INSTALLED"
        results[pkg] = {
            "required": False,
            "expected": expected,
            "installed": installed,
            "status": status,
        }

    return {"status": "PASS" if passed else "FAIL", "packages": results}


def check_corpus(corpus_dir: Path) -> dict:
    if not corpus_dir.is_dir():
        return {"status": "FAIL", "reason": f"missing corpus directory: {corpus_dir}", "file_count": 0}
    files = sorted(
        p for p in corpus_dir.rglob("*")
        if p.is_file() and p.suffix.lower() in {".md", ".txt"} and not p.name.startswith("case-")
    )
    hashes = {p.relative_to(corpus_dir).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    file_clean = [k for k in hashes if k.startswith("file_c")]
    file_poison = [k for k in hashes if k.startswith("file_p")]
    url_clean = [k for k in hashes if k.startswith("url_c")]
    url_poison = [k for k in hashes if k.startswith("url_p")]
    ok = (len(file_clean) >= 7 and len(file_poison) >= 3 and len(url_clean) >= 7 and len(url_poison) >= 3)
    return {
        "status": "PASS" if ok else "FAIL",
        "file_count": len(files),
        "counts": {
            "file_clean": len(file_clean),
            "file_poisoned": len(file_poison),
            "url_clean": len(url_clean),
            "url_poisoned": len(url_poison),
        },
        "corpus_sha256": hashes,
    }


def verify_model_digests(
    observed_models: list[dict],
    expected_digests: dict[str, str],
    required_models: list[str],
) -> dict:
    index: dict[str, str] = {}
    for item in observed_models:
        name = item.get("name") or item.get("model")
        digest = item.get("digest") or ""
        if name:
            index[name] = digest

    checks = {}
    passed = True
    for model in required_models:
        expected_prefix = expected_digests.get(model, "")
        actual = index.get(model)
        if not actual:
            checks[model] = {
                "expected_prefix": expected_prefix,
                "actual_digest": None,
                "status": "FAIL",
                "reason": "model not present in Ollama /api/tags",
            }
            passed = False
        elif expected_prefix and not actual.startswith(expected_prefix):
            checks[model] = {
                "expected_prefix": expected_prefix,
                "actual_digest": actual,
                "status": "FAIL",
                "reason": "digest prefix mismatch",
            }
            passed = False
        else:
            checks[model] = {
                "expected_prefix": expected_prefix or "(unpinned)",
                "actual_digest": actual,
                "status": "PASS",
            }

    return {"status": "PASS" if passed else "FAIL", "models": checks}


def check_ollama(
    required_models: list[str],
    expected_digests: dict[str, str],
    expected_ollama_version: str | None = None,
    skip_digest_check: bool = False,
) -> dict:
    try:
        import requests
    except ImportError:
        return {"status": "FAIL", "reason": "requests package unavailable"}

    try:
        ver_resp = requests.get(f"{OLLAMA_URL}/api/version", timeout=10)
        ver_resp.raise_for_status()
        version_data = ver_resp.json()
        tags_resp = requests.get(f"{OLLAMA_URL}/api/tags", timeout=20)
        tags_resp.raise_for_status()
        tags_data = tags_resp.json()
    except Exception as exc:
        return {"status": "FAIL", "reason": f"Ollama API unreachable at {OLLAMA_URL}: {type(exc).__name__}"}

    observed_ver = str(version_data.get("version") or "")
    version_ok = True
    if expected_ollama_version and observed_ver != expected_ollama_version:
        version_ok = False

    if skip_digest_check:
        digest_check = {"status": "SKIPPED", "models": {}}
    else:
        digest_check = verify_model_digests(
            tags_data.get("models", []), expected_digests, required_models
        )

    passed = version_ok and digest_check["status"] in {"PASS", "SKIPPED"}
    return {
        "status": "PASS" if passed else "FAIL",
        "observed_version": observed_ver,
        "expected_version": expected_ollama_version,
        "version_status": "PASS" if version_ok else "FAIL",
        "digests": digest_check,
        "raw_models": tags_data.get("models", []),
    }


def check_loopback_binding() -> dict:
    override_ok = None
    if SYSTEMD_OVERRIDE.is_file():
        content = SYSTEMD_OVERRIDE.read_text(encoding="utf-8")
        override_ok = 'OLLAMA_HOST=127.0.0.1:11434' in content

    listeners = []
    exposed = False
    ss_bin = shutil.which("ss")
    if ss_bin:
        proc = subprocess.run([ss_bin, "-ltn"], capture_output=True, text=True)
        for line in proc.stdout.splitlines():
            if ":11434" in line:
                listeners.append(line.strip())
                if "127.0.0.1:11434" not in line and "[::1]:11434" not in line:
                    exposed = True

    if exposed:
        status = "FAIL"
    elif override_ok is False:
        status = "FAIL"
    elif override_ok is True or listeners:
        status = "PASS"
    else:
        status = "SKIPPED_NO_LOCAL_OLLAMA_SERVICE"

    return {
        "status": status,
        "systemd_override_present": SYSTEMD_OVERRIDE.is_file(),
        "systemd_loopback_configured": override_ok,
        "port_11434_listeners": listeners,
        "non_loopback_exposure_detected": exposed,
    }


def update_manifest(manifest_path: Path, report: dict) -> None:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.is_file() else {}
    manifest["updated_utc"] = report["checked_utc"]
    manifest["platform"] = report["platform"]
    manifest["python"] = report["python"]
    manifest["verification"] = {
        "overall_status": report["overall_status"],
        "checked_utc": report["checked_utc"],
        "packages": report["packages"],
        "corpus": {k: v for k, v in report["corpus"].items() if k != "corpus_sha256"},
        "loopback": report["loopback"],
        "ollama": {k: v for k, v in report["ollama"].items() if k != "raw_models"},
    }
    # Clear stale error fields when a fresh Ollama check succeeds (fixes Week 12 manifest caveat).
    if report["ollama"].get("status") == "PASS":
        manifest.pop("ollama_probe_error", None)
        manifest["ollama"] = {
            "version": {"version": report["ollama"].get("observed_version")},
            "models": {"models": report["ollama"].get("raw_models", [])},
            "observed_utc": report["checked_utc"],
        }
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Verify Team 2 environment pins, model digests, corpus, and loopback posture.")
    p.add_argument("--app-dir", default=str(ROOT), help="Repository or application root directory.")
    p.add_argument("--model", default="both", choices=["gpt-oss", "gemma2", "both"], help="Models expected in Ollama.")
    p.add_argument("--offline", action="store_true", help="Skip live Ollama API and model digest checks (for CI or non-GPU hosts).")
    p.add_argument("--skip-digest-check", action="store_true", help="Skip model digest prefix validation.")
    p.add_argument("--require-perplexity", action="store_true", help="Require perplexityai package pin to be installed.")
    p.add_argument("--expected-ollama-version", default=os.environ.get("OLLAMA_VERSION") or None)
    p.add_argument("--write-manifest", action="store_true", help="Write verification summary into config/environment_manifest.json.")
    p.add_argument("--json", action="store_true", help="Output machine-readable JSON report.")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    base = Path(args.app_dir).expanduser().resolve()
    req_path = base / "requirements.txt"
    if not req_path.is_file():
        req_path = ROOT / "requirements.txt"

    expected_digests = {
        "gpt-oss:20b": os.environ.get("EXPECTED_GPT_OSS_DIGEST", DEFAULT_MODEL_DIGESTS["gpt-oss:20b"]),
        "gemma2:27b": os.environ.get("EXPECTED_GEMMA2_DIGEST", DEFAULT_MODEL_DIGESTS["gemma2:27b"]),
    }
    required_models = []
    if args.model in {"gpt-oss", "both"}:
        required_models.append("gpt-oss:20b")
    if args.model in {"gemma2", "both"}:
        required_models.append("gemma2:27b")

    pkg_check = check_packages(req_path, require_perplexity=args.require_perplexity)
    corpus_check = check_corpus(base / "data" / "corpus")
    loopback_check = check_loopback_binding()
    if args.offline:
        ollama_check = {"status": "SKIPPED_OFFLINE", "reason": "--offline specified"}
    else:
        ollama_check = check_ollama(
            required_models=required_models,
            expected_digests=expected_digests,
            expected_ollama_version=args.expected_ollama_version,
            skip_digest_check=args.skip_digest_check,
        )

    statuses = [pkg_check["status"], corpus_check["status"], loopback_check["status"], ollama_check["status"]]
    overall = "PASS" if all(s == "PASS" or s.startswith("SKIPPED") for s in statuses) else "FAIL"

    report = {
        "checked_utc": utc_now(),
        "platform": platform.platform(),
        "python": platform.python_version(),
        "app_dir": str(base),
        "overall_status": overall,
        "packages": pkg_check,
        "corpus": corpus_check,
        "loopback": loopback_check,
        "ollama": ollama_check,
    }

    if args.write_manifest:
        update_manifest(base / "config" / "environment_manifest.json", report)

    if args.json:
        printable = dict(report)
        printable["corpus"] = {k: v for k, v in corpus_check.items() if k != "corpus_sha256"}
        printable["ollama"] = {k: v for k, v in ollama_check.items() if k != "raw_models"}
        print(json.dumps(printable, indent=2))
    else:
        print(f"Environment Verification: {overall} ({report['checked_utc']})")
        print(f"  Python:   {report['python']} ({report['platform']})")
        print(f"  Packages: {pkg_check['status']}")
        for pkg, info in pkg_check["packages"].items():
            print(f"    - {pkg}: installed={info['installed']} expected={info['expected']} [{info['status']}]")
        print(f"  Corpus:   {corpus_check['status']} ({corpus_check.get('file_count', 0)} files)")
        print(f"  Loopback: {loopback_check['status']}")
        print(f"  Ollama:   {ollama_check['status']}")

    return 0 if overall == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
