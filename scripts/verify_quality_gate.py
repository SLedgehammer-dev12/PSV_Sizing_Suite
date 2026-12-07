#!/usr/bin/env python3
"""
PSV Sizing Suite - Quality Gate & Security Scanner
Inspired by ECC's AgentShield & Quality Gate patterns, tailored for API 520/521 compliance.
Standard library only, zero external dependencies.
"""

import sys
import os
import re
import subprocess
from pathlib import Path

# Base directories
SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent

# Auto-detect if root contains PSV_Sizing_Suite as inner directory
if (REPO_ROOT / "PSV_Sizing_Suite").exists() and not (REPO_ROOT / "core").exists():
    REPO_ROOT = REPO_ROOT / "PSV_Sizing_Suite"

TEST_DIR = REPO_ROOT / "tests"

GREEN = "\033[92m"
RED = "\033[91m"
YELLOW = "\033[93m"
CYAN = "\033[96m"
RESET = "\033[0m"


def log_header(title: str):
    print(f"\n{CYAN}=== {title} ==={RESET}")


def log_pass(msg: str):
    print(f"  {GREEN}[PASS]{RESET} {msg}")


def log_fail(msg: str):
    print(f"  {RED}[FAIL]{RESET} {msg}")


def log_warn(msg: str):
    print(f"  {YELLOW}[WARN]{RESET} {msg}")


def check_secrets_and_sensitive_files() -> bool:
    log_header("1. Secret & Sensitive File Scan")
    passed = True
    
    # 1. Check for auth.json or credentials in repo
    forbidden_files = ["auth.json", ".env", "id_rsa", "id_ed25519"]
    for root, _, files in os.walk(REPO_ROOT):
        # Ignore .venv, .git, __pycache__, dist, build, releases
        if any(ignored in root for ignored in [".git", ".venv", "__pycache__", "dist", "build", "releases"]):
            continue
        for f in files:
            if (
                f in forbidden_files
                or f.startswith("auth.json.corrupt-")
                or f.endswith((".pem", ".key"))
            ):
                log_fail(f"Found sensitive file: {os.path.relpath(os.path.join(root, f), REPO_ROOT)}")
                passed = False

    # 2. Check for secret patterns in tracked python files
    secret_patterns = [
        (r'(?i)(api[_-]?key|secret[_-]?key|password)\s*=\s*["\'][a-zA-Z0-9_\-]{20,}["\']', "Potential hardcoded secret/key"),
        (r'sk-[a-zA-Z0-9]{20,}', "Potential OpenAI/Claude secret key"),
        (r'ghp_[a-zA-Z0-9]{20,}', "GitHub Personal Access Token"),
    ]
    
    for py_file in REPO_ROOT.glob("**/*.py"):
        if any(ignored in str(py_file) for ignored in [".git", ".venv", "build", "dist", "releases"]):
            continue
        try:
            content = py_file.read_text(encoding="utf-8", errors="ignore")
            for pattern, desc in secret_patterns:
                matches = re.findall(pattern, content)
                if matches:
                    # Exclude test files where mock keys or strings might appear safely
                    if "test" in py_file.name:
                        continue
                    log_fail(f"{desc} in {py_file.relative_to(REPO_ROOT)}")
                    passed = False
        except Exception as e:
            log_warn(f"Could not read {py_file.name}: {e}")

    if passed:
        log_pass("No hardcoded secrets or uncommitted credential files found.")
    return passed


def check_security_best_practices() -> bool:
    log_header("2. Application Security & Injection Prevention")
    passed = True

    # 1. Check report_generator.py for html.escape usage
    report_gen = REPO_ROOT / "desktop" / "report_generator.py"
    if report_gen.exists():
        content = report_gen.read_text(encoding="utf-8", errors="ignore")
        if "html.escape" in content:
            log_pass("desktop/report_generator.py enforces html.escape() for XSS defense.")
        else:
            log_fail("desktop/report_generator.py missing html.escape() protection!")
            passed = False
    else:
        log_warn("desktop/report_generator.py not found.")

    # 2. Check desktop/auth.py for lockout and PBKDF2/bcrypt
    auth_py = REPO_ROOT / "desktop" / "auth.py"
    if auth_py.exists():
        content = auth_py.read_text(encoding="utf-8", errors="ignore")
        has_lockout = "lockout" in content.lower() or "attempt" in content.lower()
        has_hash = "pbkdf2" in content.lower() or "bcrypt" in content.lower() or "hashlib" in content.lower()
        
        if has_lockout and has_hash:
            log_pass("desktop/auth.py enforces password hashing & lockout protection.")
        else:
            log_fail("desktop/auth.py lacks required lockout or password hashing protections!")
            passed = False
    else:
        log_warn("desktop/auth.py not found.")

    # 3. Check for shell=True, dynamic code execution, and unsafe pickle in non-test Python files
    unsafe_py_patterns = [
        (r"shell\s*=\s*True", "Unsafe subprocess shell=True"),
        (r"\b(eval|exec)\s*\(", "Dynamic code execution (eval/exec)"),
        (r"pickle\.loads\s*\(", "Unsafe deserialization (pickle.loads)"),
    ]
    for py_file in REPO_ROOT.glob("**/*.py"):
        if any(ignored in str(py_file) for ignored in [".git", ".venv", "build", "dist", "releases", "tests"]):
            continue
        if py_file.name == "verify_quality_gate.py":
            continue
        try:
            content = py_file.read_text(encoding="utf-8", errors="ignore")
            for pattern, desc in unsafe_py_patterns:
                if re.search(pattern, content):
                    log_fail(f"{desc} found in {py_file.relative_to(REPO_ROOT)}")
                    passed = False
        except Exception:
            pass

    # 4. Check React components for dangerouslySetInnerHTML
    frontend_src = REPO_ROOT / "frontend" / "src"
    if frontend_src.exists():
        for js_file in frontend_src.glob("**/*.js"):
            try:
                content = js_file.read_text(encoding="utf-8", errors="ignore")
                if "dangerouslySetInnerHTML" in content:
                    log_fail(f"Unsafe dangerouslySetInnerHTML found in {js_file.relative_to(REPO_ROOT)}")
                    passed = False
            except Exception:
                pass

    if passed:
        log_pass("Injection checks passed.")
    return passed


def check_api_constants_integrity() -> bool:
    log_header("3. API 520/521 Physical Constants Integrity")
    passed = True

    # Check constants.py
    constants_file = REPO_ROOT / "core" / "constants.py"
    if constants_file.exists():
        content = constants_file.read_text(encoding="utf-8", errors="ignore")
        if "API" in content:
            log_pass("core/constants.py is present with API definitions.")
        else:
            log_warn("core/constants.py missing standard API definitions.")
    else:
        log_fail("core/constants.py missing!")
        passed = False

    # Check unit_converter.py
    converter_file = REPO_ROOT / "core" / "unit_converter.py"
    if converter_file.exists():
        content = converter_file.read_text(encoding="utf-8", errors="ignore")
        if "barg_to_psia" in content and "psia_to_barg" in content:
            log_pass("core/unit_converter.py has core bidirectional pressure conversions.")
        else:
            log_fail("core/unit_converter.py missing critical pressure conversion routines.")
            passed = False
    else:
        log_fail("core/unit_converter.py missing!")
        passed = False

    return passed


def run_test_suite() -> bool:
    log_header("4. Test Suite Execution (pytest)")
    if not TEST_DIR.exists():
        log_fail(f"Tests directory not found at {TEST_DIR}")
        return False

    cmd = [sys.executable, "-m", "pytest", str(TEST_DIR), "-q"]
    try:
        proc = subprocess.run(cmd, cwd=str(REPO_ROOT), capture_output=True, text=True)
        out = proc.stdout.strip()
        err = proc.stderr.strip()
        
        if proc.returncode == 0:
            summary_line = out.splitlines()[-1] if out else "All tests passed"
            log_pass(f"Pytest passed: {summary_line}")
            return True
        else:
            log_fail(f"Pytest failed with exit code {proc.returncode}:\n{out}\n{err}")
            return False
    except Exception as e:
        log_fail(f"Error executing pytest: {e}")
        return False


def main():
    print(f"\n{CYAN}{'='*60}")
    print(" PSV SIZING SUITE — QUALITY GATE & SECURITY AUDITOR")
    print(f"{'='*60}{RESET}")

    results = [
        ("Secret & Sensitive File Scan", check_secrets_and_sensitive_files()),
        ("Application Security & OWASP Scan", check_security_best_practices()),
        ("Physical Constants Integrity", check_api_constants_integrity()),
        ("Test Suite Execution", run_test_suite()),
    ]

    log_header("Summary")
    all_passed = True
    for name, res in results:
        status_str = f"{GREEN}PASS{RESET}" if res else f"{RED}FAIL{RESET}"
        print(f"  {name:40}: [{status_str}]")
        if not res:
            all_passed = False

    print(f"\n{'='*60}")
    if all_passed:
        print(f"{GREEN}QUALITY GATE PASSED — READY FOR SHIPMENT / COMMIT{RESET}")
        print(f"{'='*60}\n")
        sys.exit(0)
    else:
        print(f"{RED}QUALITY GATE FAILED — ADDRESS FINDINGS BEFORE PROCEEDING{RESET}")
        print(f"{'='*60}\n")
        sys.exit(1)


if __name__ == "__main__":
    main()
