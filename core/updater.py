"""Pure-Python update engine for PSV Sizing Suite.

Implements HYDRO-grade update verification and installation primitives:
- Strict HTTPS URL allowlisting (API + download + post-redirect targets)
- Strict-TLS urllib with certifi + OS native fallbacks (curl / PowerShell)
- Thread-safe ETag conditional caching for GitHub Releases API queries
- Mandatory SHA-256 verification (GitHub asset digest or .sha256.txt sidecar)
- Fail-closed Ed25519 detached signature verification (.sig / .minisig)
- Zip Slip, symlink, file-count, total-size, and compression-ratio guards
- RuntimeContext detection for frozen builds vs source checkouts
- Structured apply_update.log recording
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import http.client
import json
import logging
import os
from pathlib import Path
import re
import secrets
import ssl
import stat
import subprocess
import sys
import tempfile
import threading
from typing import Any, Callable
import urllib.error
import urllib.parse
import urllib.request
import zipfile

from core import __version_tag__

logger = logging.getLogger(__name__)

APP_VERSION = __version_tag__
GITHUB_OWNER = "SLedgehammer-dev12"
GITHUB_REPO = "PSV_Sizing_Suite"
GITHUB_RELEASES_URL = (
    f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/releases/latest"
)
GITHUB_RELEASES_PAGE = (
    f"https://github.com/{GITHUB_OWNER}/{GITHUB_REPO}/releases/latest"
)

ALLOWED_DOWNLOAD_HOSTS = (
    "github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
)
ALLOWED_API_HOSTS = ("api.github.com",)

DEFAULT_TIMEOUT_SECONDS = 15
DOWNLOAD_TIMEOUT_SECONDS = 60
MAX_EXTRACTED_BYTES = 512 * 1024 * 1024  # 512 MB
MAX_EXTRACTED_FILES = 5000
MAX_COMPRESSION_RATIO = 200
UPDATE_LOG_NAME = "apply_update.log"

# Embedded Ed25519 public key (base64 32-byte key). Left empty until a release
# signing keypair is provisioned via scripts/update_signing.py; can also be
# supplied/rotated via PSV_UPDATE_PUBKEY.
UPDATE_SIGNING_PUBLIC_KEY = ""

SIGNATURE_ENV_PUBKEY = "PSV_UPDATE_PUBKEY"
SIGNATURE_ENV_ALLOW_UNSIGNED = "PSV_ALLOW_UNSIGNED_UPDATE"
SIGNATURE_ENV_REQUIRED = "PSV_REQUIRE_SIGNATURE"
SIGNATURE_URL_SUFFIXES = (".sig", ".minisig")
_SIGNATURE_FALSE_VALUES = frozenset({"0", "false", "no", "off"})
_SIGNATURE_ALGORITHM_MINISIGN = (b"Ed", b"ED")

_RELEASE_ETAG_LOCK = threading.Lock()
_RELEASE_ETAG_CACHE: dict[str, tuple[str, Any]] = {}


class UpdateError(RuntimeError):
    """Domain error raised for update fetch, verification, or install failures."""


@dataclass(frozen=True)
class ReleaseAsset:
    name: str
    download_url: str
    size: int = 0
    digest: str | None = None


@dataclass(frozen=True)
class UpdateInfo:
    current_version: str
    latest_version: str
    tag_name: str
    html_url: str
    body: str
    published_at: str
    asset: ReleaseAsset | None
    update_available: bool
    source_repository: str = f"{GITHUB_OWNER}/{GITHUB_REPO}"


@dataclass(frozen=True)
class RuntimeContext:
    frozen: bool
    can_self_update: bool
    is_managed: bool
    os_name: str
    executable_path: Path
    install_dir: Path


def parse_version(version_str: str) -> tuple[int, int, int]:
    """Parse version tag like ``v2.5.0`` into ``(2, 5, 0)``."""
    match = re.search(r"v?(\d+)\.(\d+)(?:\.(\d+))?", str(version_str or ""))
    if not match:
        return (0, 0, 0)
    return (int(match.group(1)), int(match.group(2)), int(match.group(3) or 0))


def get_runtime_context() -> RuntimeContext:
    """Detect whether the app runs frozen, managed, or inside a source tree."""
    os_name = os.name
    sys_name = "Windows" if sys.platform.startswith("win") else (
        "Darwin" if sys.platform == "darwin" else "Linux"
    )
    frozen = bool(getattr(sys, "frozen", False))
    executable_path = Path(sys.executable if frozen else __file__).resolve()
    install_dir = executable_path.parent if frozen else Path(__file__).resolve().parent.parent
    is_managed = False
    can_self_update = False

    if frozen and sys_name == "Windows":
        if "program files" in str(install_dir).lower():
            is_managed = True
        can_self_update = executable_path.suffix.lower() == ".exe" and (
            is_managed or os.access(install_dir, os.W_OK)
        )
    elif frozen and sys_name == "Darwin":
        app_bundle = (
            executable_path.parents[2]
            if len(executable_path.parents) >= 3 and executable_path.parents[2].suffix == ".app"
            else executable_path.parent
        )
        install_dir = app_bundle.parent if app_bundle.suffix == ".app" else executable_path.parent
        translocated = "/AppTranslocation/" in app_bundle.as_posix()
        can_self_update = (
            app_bundle.suffix == ".app"
            and not translocated
            and (os.access(install_dir, os.W_OK) or os.access("/Applications", os.W_OK))
        )

    return RuntimeContext(
        frozen=frozen,
        can_self_update=can_self_update,
        is_managed=is_managed,
        os_name=sys_name or os_name,
        executable_path=executable_path,
        install_dir=install_dir,
    )


def select_asset(assets: list[dict[str, Any]], platform_info: dict[str, Any]) -> dict[str, Any] | None:
    """Select matching release asset dict for the target platform metadata."""
    if not assets:
        return None
    os_name = platform_info.get("os", "")
    is_managed = bool(platform_info.get("is_managed", False))
    for asset in assets:
        name = str(asset.get("name", ""))
        if os_name == "Windows":
            if is_managed and "Setup_" in name and name.endswith(".exe"):
                return asset
            if not is_managed and "Desktop_" in name and name.endswith(".zip"):
                return asset
        elif os_name == "Darwin" and name.endswith(".dmg"):
            return asset
    return None


def is_allowed_url(url: str, *, allow_api: bool = False) -> bool:
    """Validate URL uses HTTPS and belongs to GitHub trusted hosts."""
    parsed = urllib.parse.urlparse(str(url or "").strip())
    if parsed.scheme != "https":
        return False
    host = (parsed.hostname or "").lower()
    if not host:
        return False
    allowed = ALLOWED_DOWNLOAD_HOSTS + (ALLOWED_API_HOSTS if allow_api else ())
    return host in allowed or host.endswith(".githubusercontent.com")


def _build_headers(accept: str) -> dict[str, str]:
    return {
        "Accept": accept,
        "User-Agent": f"PSV_Sizing_Suite-updater/{APP_VERSION}",
    }


def _ssl_context() -> ssl.SSLContext:
    """Build strict TLS SSLContext using certifi bundle when available."""
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def _is_tls_error(exc: BaseException) -> bool:
    if isinstance(exc, ssl.SSLError):
        return True
    reason = getattr(exc, "reason", None)
    if isinstance(reason, ssl.SSLError):
        return True
    text = f"{exc!s} {reason or ''!s}".lower()
    return any(tok in text for tok in ("certificate", "ssl", "tls", "issuer"))


def _powershell_literal(value: str) -> str:
    return value.replace("'", "''")


def _powershell_headers_block(headers: dict[str, str]) -> str:
    lines = ["$headers = @{}"]
    for key, value in headers.items():
        lines.append(f"$headers['{_powershell_literal(key)}'] = '{_powershell_literal(value)}'")
    return "\n".join(lines)


def _run_powershell(script: str, timeout_seconds: int) -> str:
    wrapped = "\n".join(
        [
            "$ErrorActionPreference = 'Stop'",
            "$ProgressPreference = 'SilentlyContinue'",
            "[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12",
            "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8",
            "$OutputEncoding = [System.Text.Encoding]::UTF8",
            script,
        ]
    )
    try:
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", wrapped],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=max(5, int(timeout_seconds) + 5),
            check=False,
        )
    except FileNotFoundError as exc:
        raise UpdateError("PowerShell bu sistemde bulunamadi.") from exc
    except subprocess.TimeoutExpired as exc:
        raise UpdateError("PowerShell ag cagrisi zaman asimina ugradi.") from exc
    except OSError as exc:
        raise UpdateError(f"PowerShell calistirilamadi: {exc}") from exc

    if completed.returncode != 0:
        detail = completed.stderr.strip() or completed.stdout.strip() or "PowerShell hatasi."
        raise UpdateError(detail)
    return completed.stdout


def _load_json_via_powershell(url: str, headers: dict[str, str], timeout_seconds: int) -> Any:
    if not is_allowed_url(url, allow_api=True):
        raise UpdateError("Guvenlik: gecersiz guncelleme adresi engellendi.")
    script = "\n".join(
        [
            _powershell_headers_block(headers),
            (
                f"$response = Invoke-RestMethod -Uri '{_powershell_literal(url)}' "
                f"-Headers $headers -TimeoutSec {max(1, int(timeout_seconds))}"
            ),
            "ConvertTo-Json -InputObject $response -Depth 12 -Compress",
        ]
    )
    raw = _run_powershell(script, timeout_seconds).strip()
    if not raw:
        raise UpdateError("PowerShell bos bir release cevabi dondurdu.")
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise UpdateError("PowerShell release cevabi JSON olarak okunamadi.") from exc


def _download_bytes_via_powershell(
    url: str,
    headers: dict[str, str],
    timeout_seconds: int,
) -> bytes | None:
    if sys.platform != "win32":
        return None
    if not is_allowed_url(url, allow_api=True):
        raise UpdateError("Guvenlik: gecersiz indirme adresi engellendi.")
    fd, tmp_name = tempfile.mkstemp(prefix="psv_ps_dl_", suffix=".tmp")
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        script = "\n".join(
            [
                _powershell_headers_block(headers),
                (
                    f"Invoke-WebRequest -Uri '{_powershell_literal(url)}' "
                    f"-Headers $headers -OutFile '{_powershell_literal(str(tmp_path))}' "
                    f"-TimeoutSec {max(1, int(timeout_seconds))}"
                ),
            ]
        )
        try:
            _run_powershell(script, timeout_seconds)
        except UpdateError as exc:
            if "404" in str(exc):
                return None
            raise
        if not tmp_path.exists():
            raise UpdateError("PowerShell indirmesi dosya olusturamadi.")
        return tmp_path.read_bytes()
    finally:
        tmp_path.unlink(missing_ok=True)


def _download_file_via_powershell(
    url: str,
    headers: dict[str, str],
    dest_path: Path,
    timeout_seconds: int,
) -> None:
    if not is_allowed_url(url, allow_api=True):
        raise UpdateError("Guvenlik: gecersiz indirme adresi engellendi.")
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    script = "\n".join(
        [
            _powershell_headers_block(headers),
            (
                f"Invoke-WebRequest -Uri '{_powershell_literal(url)}' "
                f"-Headers $headers -OutFile '{_powershell_literal(str(dest_path))}' "
                f"-TimeoutSec {max(1, int(timeout_seconds))}"
            ),
        ]
    )
    _run_powershell(script, timeout_seconds)
    if not dest_path.exists() or dest_path.stat().st_size <= 0:
        raise UpdateError("PowerShell indirmesi bos bir dosya olusturdu.")


def _load_json_via_curl(url: str, headers: dict[str, str], timeout_seconds: int) -> Any:
    """macOS/Unix strict-TLS JSON fallback via system ``curl``."""
    if not is_allowed_url(url, allow_api=True):
        raise UpdateError("Guvenlik: gecersiz guncelleme adresi engellendi.")
    cmd = [
        "curl",
        "-fsSL",
        "--proto",
        "=https",
        "--tlsv1.2",
        "--max-time",
        str(max(1, int(timeout_seconds))),
    ]
    for key, value in headers.items():
        cmd.extend(["-H", f"{key}: {value}"])
    cmd.append(url)
    try:
        completed = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=max(2, int(timeout_seconds) + 3),
            check=False,
        )
    except FileNotFoundError as exc:
        raise UpdateError("Sistem curl araci bulunamadi.") from exc
    except subprocess.TimeoutExpired as exc:
        raise UpdateError("curl ag cagrisi zaman asimina ugradi.") from exc
    except OSError as exc:
        raise UpdateError(f"curl calistirilamadi: {exc}") from exc

    if completed.returncode != 0:
        detail = completed.stderr.strip() or completed.stdout.strip() or f"cikis {completed.returncode}"
        raise UpdateError(detail)
    raw = completed.stdout.strip()
    if not raw:
        raise UpdateError("curl bos bir release cevabi dondurdu.")
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise UpdateError("curl release cevabi JSON olarak okunamadi.") from exc


def _download_bytes_via_curl(
    url: str,
    headers: dict[str, str],
    timeout_seconds: int,
) -> bytes | None:
    """macOS/Unix strict-TLS fallback via system ``curl``; returns ``None`` on 404."""
    if sys.platform == "win32":
        return None
    if not is_allowed_url(url, allow_api=True):
        raise UpdateError("Guvenlik: gecersiz indirme adresi engellendi.")
    fd, tmp_name = tempfile.mkstemp(prefix="psv_curl_dl_", suffix=".tmp")
    os.close(fd)
    tmp_path = Path(tmp_name)
    cmd = [
        "curl",
        "-sSL",
        "--proto",
        "=https",
        "--tlsv1.2",
        "--max-time",
        str(max(1, int(timeout_seconds))),
        "-o",
        str(tmp_path),
        "-w",
        "%{http_code}",
    ]
    for key, value in headers.items():
        cmd.extend(["-H", f"{key}: {value}"])
    cmd.append(url)
    try:
        try:
            completed = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=max(2, int(timeout_seconds) + 3),
                check=False,
            )
        except FileNotFoundError as exc:
            raise UpdateError("Sistem curl araci bulunamadi.") from exc
        except subprocess.TimeoutExpired as exc:
            raise UpdateError("curl ag cagrisi zaman asimina ugradi.") from exc
        except OSError as exc:
            raise UpdateError(f"curl calistirilamadi: {exc}") from exc

        status_code = completed.stdout.strip()
        if status_code == "404":
            return None
        if completed.returncode != 0 or not status_code.startswith("2"):
            detail = completed.stderr.strip() or (
                f"HTTP {status_code}" if status_code else f"cikis {completed.returncode}"
            )
            raise UpdateError(detail)
        return tmp_path.read_bytes()
    finally:
        tmp_path.unlink(missing_ok=True)


def _download_file_via_curl(
    url: str,
    headers: dict[str, str],
    dest_path: Path,
    timeout_seconds: int,
) -> None:
    if not is_allowed_url(url, allow_api=True):
        raise UpdateError("Guvenlik: gecersiz indirme adresi engellendi.")
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "curl",
        "-fsSL",
        "--proto",
        "=https",
        "--tlsv1.2",
        "--max-time",
        str(max(1, int(timeout_seconds))),
        "-o",
        str(dest_path),
    ]
    for key, value in headers.items():
        cmd.extend(["-H", f"{key}: {value}"])
    cmd.append(url)
    try:
        completed = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=max(5, int(timeout_seconds) + 5),
            check=False,
        )
    except FileNotFoundError as exc:
        raise UpdateError("Sistem curl araci bulunamadi.") from exc
    except subprocess.TimeoutExpired as exc:
        raise UpdateError("curl indirme cagrisi zaman asimina ugradi.") from exc
    except OSError as exc:
        raise UpdateError(f"curl calistirilamadi: {exc}") from exc

    if completed.returncode != 0:
        detail = completed.stderr.strip() or completed.stdout.strip() or f"cikis {completed.returncode}"
        raise UpdateError(detail)
    if not dest_path.exists() or dest_path.stat().st_size <= 0:
        raise UpdateError("curl indirmesi bos bir dosya olusturdu.")


def fetch_release_json(
    url: str = GITHUB_RELEASES_URL,
    headers: dict[str, str] | None = None,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Fetch GitHub release metadata JSON using ETag cache and strict-TLS fallback."""
    if not is_allowed_url(url, allow_api=True):
        raise UpdateError("Guvenlik: yalnizca HTTPS GitHub API adresleri kabul edilir.")

    req_headers = dict(headers or _build_headers("application/vnd.github+json"))
    with _RELEASE_ETAG_LOCK:
        cached = _RELEASE_ETAG_CACHE.get(url)
    if cached is not None:
        req_headers.setdefault("If-None-Match", cached[0])

    request = urllib.request.Request(url, headers=req_headers)
    ctx = _ssl_context()
    payload: Any = None
    fallback_exc: Exception | None = None

    for attempt in range(2):
        try:
            with urllib.request.urlopen(request, timeout=timeout, context=ctx) as response:
                final_url = response.geturl() or url
                if not is_allowed_url(final_url, allow_api=True):
                    raise UpdateError("Guvenlik: yonlendirme guvenilmeyen bir adrese cikti.")
                payload = json.loads(response.read().decode("utf-8"))
                resp_headers = getattr(response, "headers", None)
                etag = resp_headers.get("ETag") if resp_headers is not None else None
                if etag and isinstance(payload, dict):
                    with _RELEASE_ETAG_LOCK:
                        _RELEASE_ETAG_CACHE[url] = (str(etag), dict(payload))
            fallback_exc = None
            break
        except urllib.error.HTTPError as exc:
            if exc.code == 304 and cached is not None:
                return dict(cached[1])
            if exc.code == 403:
                raise UpdateError(
                    "GitHub API rate limit asildi. Lutfen daha sonra tekrar deneyin."
                ) from exc
            raise UpdateError(f"GitHub API hatasi: {exc.code} {exc.reason}") from exc
        except (urllib.error.URLError, ssl.SSLError, TimeoutError) as exc:
            fallback_exc = exc
            break
        except http.client.HTTPException as exc:
            fallback_exc = exc
            if attempt == 0:
                continue
            break
        except json.JSONDecodeError as exc:
            raise UpdateError("GitHub API yaniti okunamadi.") from exc

    if fallback_exc is not None:
        if not _is_tls_error(fallback_exc):
            raise UpdateError("Internet baglantisi kontrol edilemedi.") from fallback_exc
        if sys.platform == "win32":
            payload = _load_json_via_powershell(url, headers or _build_headers("application/vnd.github+json"), timeout)
        else:
            payload = _load_json_via_curl(url, headers or _build_headers("application/vnd.github+json"), timeout)

    if not isinstance(payload, dict):
        raise UpdateError("GitHub API yaniti beklenen dict formatinda degil.")
    return payload


def download_bytes(
    url: str,
    headers: dict[str, str] | None = None,
    timeout: int = 20,
) -> bytes | None:
    """Download small sidecar files (.sha256.txt, .sig) safely. Returns None on 404."""
    if not is_allowed_url(url):
        raise UpdateError("Guvenlik: yalnizca HTTPS GitHub indirme baglantilari kabul edilir.")

    req_headers = dict(headers or _build_headers("application/octet-stream"))
    request = urllib.request.Request(url, headers=req_headers)
    ctx = _ssl_context()
    try:
        with urllib.request.urlopen(request, timeout=timeout, context=ctx) as response:
            final_url = response.geturl() or url
            if not is_allowed_url(final_url):
                raise UpdateError("Guvenlik: yonlendirme guvenilmeyen bir adrese cikti, indirme engellendi.")
            return response.read()
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return None
        raise UpdateError(f"Dosya indirilemedi (HTTP {exc.code}).") from exc
    except (urllib.error.URLError, ssl.SSLError, TimeoutError) as exc:
        if not _is_tls_error(exc):
            raise UpdateError("Indirme basarisiz: Internet baglantisi kontrol edilemedi.") from exc
        if sys.platform == "win32":
            return _download_bytes_via_powershell(url, req_headers, timeout)
        return _download_bytes_via_curl(url, req_headers, timeout)


def download_asset_to_file(
    url: str,
    dest_path: Path,
    timeout: int = DOWNLOAD_TIMEOUT_SECONDS,
    progress_cb: Callable[[int, int, str], None] | None = None,
    cancel_cb: Callable[[], bool] | None = None,
) -> str:
    """Download a release asset to ``dest_path`` with strict URL/TLS checks; return SHA-256 hex."""
    if not is_allowed_url(url):
        raise UpdateError("Guvenlik: yalnizca HTTPS GitHub indirme baglantilari kabul edilir.")

    dest_path = Path(dest_path)
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    filename = dest_path.name
    req_headers = _build_headers("application/octet-stream")
    request = urllib.request.Request(url, headers=req_headers)
    ctx = _ssl_context()
    sha256 = hashlib.sha256()

    try:
        with urllib.request.urlopen(request, timeout=timeout, context=ctx) as response:
            final_url = response.geturl() or url
            if not is_allowed_url(final_url):
                raise UpdateError("Guvenlik: yonlendirme guvenilmeyen bir adrese cikti, indirme engellendi.")
            total = int(response.headers.get("Content-Length", 0) or 0)
            downloaded = 0
            chunk_size = 65536
            with dest_path.open("wb") as handle:
                while True:
                    if cancel_cb and cancel_cb():
                        handle.close()
                        dest_path.unlink(missing_ok=True)
                        raise UpdateError("Indirme iptal edildi.")
                    chunk = response.read(chunk_size)
                    if not chunk:
                        break
                    handle.write(chunk)
                    sha256.update(chunk)
                    downloaded += len(chunk)
                    if progress_cb:
                        progress_cb(downloaded, total, filename)
        return sha256.hexdigest().lower()
    except urllib.error.HTTPError as exc:
        dest_path.unlink(missing_ok=True)
        raise UpdateError(f"Indirme hatasi: HTTP {exc.code} {exc.reason}") from exc
    except (urllib.error.URLError, ssl.SSLError, TimeoutError) as exc:
        dest_path.unlink(missing_ok=True)
        if not _is_tls_error(exc):
            raise UpdateError("Indirme basarisiz: Internet baglantisi kontrol edilemedi.") from exc
        if sys.platform == "win32":
            _download_file_via_powershell(url, req_headers, dest_path, timeout)
        else:
            _download_file_via_curl(url, req_headers, dest_path, timeout)
        actual = _compute_file_sha256(dest_path)
        size = dest_path.stat().st_size
        if progress_cb:
            progress_cb(size, size, filename)
        return actual


def _compute_file_sha256(file_path: Path) -> str:
    h = hashlib.sha256()
    with Path(file_path).open("rb") as handle:
        while True:
            chunk = handle.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().lower()


def checksum_candidate_urls(asset_download_url: str) -> list[str]:
    """Return candidate sidecar checksum URLs ordered by priority."""
    candidates: list[str] = []

    def add(u: str) -> None:
        if u and u not in candidates:
            candidates.append(u)

    add(f"{asset_download_url}.sha256.txt")
    base_url = asset_download_url.split("?", 1)[0]
    directory, _, filename = base_url.rpartition("/")
    prefix = f"{directory}/" if directory else ""
    stem = filename
    for ext in (".exe", ".zip", ".dmg", ".tar.gz", ".tgz"):
        if stem.lower().endswith(ext):
            stem = stem[: -len(ext)]
            break
    add(f"{prefix}{stem}.sha256.txt")
    return candidates


def resolve_expected_sha256(
    asset_download_url: str,
    api_digest: str | None = None,
    timeout: int = 20,
) -> str:
    """Resolve 64-hex SHA-256 checksum from GitHub API digest or .sha256.txt sidecar."""
    if api_digest:
        cleaned = api_digest.strip()
        if cleaned.lower().startswith("sha256:"):
            cleaned = cleaned[len("sha256:"):].strip()
        if re.fullmatch(r"[0-9a-fA-F]{64}", cleaned):
            return cleaned.lower()

    for candidate_url in checksum_candidate_urls(asset_download_url):
        raw = download_bytes(candidate_url, headers=_build_headers("text/plain"), timeout=timeout)
        if raw is None:
            continue
        content = raw.decode("utf-8", errors="replace").strip()
        parts = content.replace("\t", " ").split()
        if not parts:
            raise UpdateError("SHA-256 dogrulama dosyasi bos.")
        checksum = parts[0].lower()
        if re.fullmatch(r"[0-9a-f]{64}", checksum) is None:
            raise UpdateError("SHA-256 dogrulama dosyasi gecersiz formatta.")
        return checksum

    raise UpdateError("Guvenlik: surum SHA256 ozeti eksik, indirme engellendi.")


def verify_sha256(file_path: Path, expected_hex: str) -> str:
    """Verify file SHA-256 digest using constant-time comparison."""
    cleaned = expected_hex.strip()
    if cleaned.lower().startswith("sha256:"):
        cleaned = cleaned[len("sha256:"):].strip()
    actual = _compute_file_sha256(Path(file_path))
    if not secrets.compare_digest(actual.lower(), cleaned.lower()):
        raise UpdateError(f"SHA256 uyusmazligi: beklenen {cleaned.lower()}, alinan {actual}")
    return actual


# --- Ed25519 signature enforcement ------------------------------------------


def _env_flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes", "on"}


def signing_public_key_material() -> str:
    """Return configured Ed25519 public key (PSV_UPDATE_PUBKEY overrides embedded)."""
    override = os.environ.get(SIGNATURE_ENV_PUBKEY, "").strip()
    if override:
        return override
    return str(UPDATE_SIGNING_PUBLIC_KEY or "").strip()


def signing_required() -> bool:
    """Whether Ed25519 signature verification is mandatory (fail-closed)."""
    if _env_flag(SIGNATURE_ENV_ALLOW_UNSIGNED):
        return False
    explicit = os.environ.get(SIGNATURE_ENV_REQUIRED, "").strip().lower()
    if explicit in _SIGNATURE_FALSE_VALUES:
        return False
    if explicit in {"1", "true", "yes", "on"}:
        return True
    return bool(signing_public_key_material())


def decode_public_key(material: str) -> bytes:
    """Decode base64/hex or file-path public key into 32 raw Ed25519 bytes."""
    candidate_path = Path(material)
    try:
        if candidate_path.is_file():
            material = candidate_path.read_text(encoding="utf-8").strip()
    except OSError:
        pass
    compact = "".join(material.split())
    if not compact:
        raise UpdateError("Guncelleme Ed25519 public key bos.")
    if re.fullmatch(r"[0-9a-fA-F]{64}", compact):
        return bytes.fromhex(compact)
    try:
        key = base64.b64decode(compact, validate=True)
    except (ValueError, TypeError) as exc:
        raise UpdateError(
            "Guncelleme imza anahtari base64 veya hex kodlu olmali "
            f"({SIGNATURE_ENV_PUBKEY})."
        ) from exc
    if len(key) != 32:
        raise UpdateError(
            f"Guncelleme imza anahtari 32 baytlik Ed25519 anahtari olmali (gelen: {len(key)})."
        )
    return key


def decode_signature_blob(data: bytes) -> bytes:
    """Decode raw 64-byte, base64, or minisign Ed25519 signature blob."""
    if not data:
        raise UpdateError("Imza dosyasi bos; guvenlik nedeniyle guncelleme iptal edildi.")
    if len(data) == 64:
        return data
    blob = data.strip()
    if not blob:
        raise UpdateError("Imza dosyasi bos; guvenlik nedeniyle guncelleme iptal edildi.")
    if blob.startswith(b"untrusted comment"):
        lines = [line.strip() for line in blob.splitlines() if line.strip()]
        if len(lines) < 2:
            raise UpdateError("Imza dosyasi minisign formatinda okunamadi.")
        try:
            blob = base64.b64decode(lines[1], validate=True)
        except (ValueError, TypeError) as exc:
            raise UpdateError("Imza dosyasi base64 olarak okunamadi.") from exc
    else:
        try:
            blob = base64.b64decode(blob, validate=True)
        except (ValueError, TypeError) as exc:
            raise UpdateError("Imza dosyasi base64 olarak okunamadi.") from exc
    if len(blob) == 74 and blob[:2] in _SIGNATURE_ALGORITHM_MINISIGN:
        blob = blob[10:]
    if len(blob) != 64:
        raise UpdateError(
            "Imza formati desteklenmiyor (64 baytlik Ed25519 imzasi bekleniyor)."
        )
    return blob


def _download_signature(asset_download_url: str, timeout: int = 20) -> bytes | None:
    for suffix in SIGNATURE_URL_SUFFIXES:
        sig_url = f"{asset_download_url}{suffix}"
        data = download_bytes(
            sig_url,
            headers=_build_headers("application/octet-stream"),
            timeout=timeout,
        )
        if data is not None and data.strip():
            return data
    return None


def verify_ed25519_signature(
    file_path: Path,
    signature_bytes: bytes,
    public_key_bytes: bytes,
) -> None:
    """Verify 64-byte Ed25519 signature over file contents."""
    try:
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    except ImportError as exc:
        raise UpdateError(
            "Imza dogrulamasi icin 'cryptography' paketi gerekli."
        ) from exc

    if len(public_key_bytes) != 32:
        raise UpdateError("Ed25519 acik anahtari 32 bayt olmali.")
    if len(signature_bytes) != 64:
        raise UpdateError("Ed25519 imzasi 64 bayt olmali.")

    key = Ed25519PublicKey.from_public_bytes(public_key_bytes)
    payload = Path(file_path).read_bytes()
    try:
        key.verify(signature_bytes, payload)
    except InvalidSignature as exc:
        raise UpdateError(
            "Imza dogrulamasi basarisiz (Ed25519). Dosya degistirilmis veya guvenilmeyen bir anahtarla imzalanmis olabilir."
        ) from exc


def verify_downloaded_asset(
    file_path: Path,
    asset_download_url: str,
    api_digest: str | None = None,
    timeout: int = 20,
) -> dict[str, Any]:
    """Verify SHA-256 (always) and Ed25519 signature (when required/configured)."""
    expected_sha = resolve_expected_sha256(
        asset_download_url,
        api_digest=api_digest,
        timeout=timeout,
    )
    actual_sha = verify_sha256(Path(file_path), expected_sha)

    required = signing_required()
    key_material = signing_public_key_material()
    if not key_material:
        if required:
            raise UpdateError(
                "Ed25519 imza dogrulamasi zorunlu ancak public key yapilandirilmamis "
                f"({SIGNATURE_ENV_PUBKEY})."
            )
        return {"sha256": actual_sha, "signature_verified": False}

    public_key = decode_public_key(key_material)
    sig_blob = _download_signature(asset_download_url, timeout=timeout)
    if sig_blob is None:
        if required:
            raise UpdateError(
                "Guvenlik: .sig imza dosyasi bulunamadi ve imza dogrulamasi zorunlu."
            )
        return {"sha256": actual_sha, "signature_verified": False}

    signature = decode_signature_blob(sig_blob)
    verify_ed25519_signature(Path(file_path), signature, public_key)
    return {"sha256": actual_sha, "signature_verified": True}


# --- Archive hardening & logging --------------------------------------------


def _normalized_member_name(name: str) -> str | None:
    normalized = name.replace("\\", "/").strip()
    if not normalized:
        return None
    if normalized.startswith("/") or re.match(r"^[A-Za-z]:", normalized):
        return None
    parts = [part for part in normalized.split("/") if part not in ("", ".")]
    if not parts or ".." in parts:
        return None
    return "/".join(parts)


def _is_zip_symlink(info: zipfile.ZipInfo) -> bool:
    return stat.S_ISLNK(info.external_attr >> 16)


def safe_extract_zip(
    zip_path: Path,
    dest_dir: Path,
    *,
    max_bytes: int = MAX_EXTRACTED_BYTES,
    max_files: int = MAX_EXTRACTED_FILES,
    max_ratio: int = MAX_COMPRESSION_RATIO,
) -> list[Path]:
    """Extract ZIP archive blocking Zip Slip, symlinks, file-count, size, and ratio bombs."""
    zip_path = Path(zip_path)
    dest_dir = Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_resolved = dest_dir.resolve()
    extracted_paths: list[Path] = []

    try:
        archive = zipfile.ZipFile(zip_path, "r")
    except zipfile.BadZipFile as exc:
        raise UpdateError("Indirilen guncelleme paketi gecerli bir zip degil.") from exc

    with archive:
        members = archive.infolist()
        if not members:
            raise UpdateError("Indirilen guncelleme paketi bos.")
        if len(members) > max_files:
            raise UpdateError(
                f"Guncelleme paketi cok fazla dosya iceriyor ({len(members)} > {max_files})."
            )

        written_total = 0
        for info in members:
            normalized = _normalized_member_name(info.filename)
            if normalized is None:
                raise UpdateError(f"Unsafe zip member path: {info.filename!r}")
            target_path = dest_dir / normalized
            try:
                target_path.resolve().relative_to(dest_resolved)
            except ValueError as exc:
                raise UpdateError(f"Unsafe zip member path: {info.filename!r}") from exc

            if _is_zip_symlink(info):
                raise UpdateError(
                    f"Guncelleme paketi sembolik baglanti iceriyor: {info.filename!r}"
                )
            if info.is_dir():
                target_path.mkdir(parents=True, exist_ok=True)
                continue

            if info.compress_size > 0 and (info.file_size / info.compress_size > max_ratio):
                raise UpdateError(
                    f"Guncelleme paketi supheli sikistirma oranina sahip: {info.filename!r}"
                )
            if info.file_size > max_bytes:
                raise UpdateError(
                    f"Guncelleme dosyasi maksimum acilmis boyut sinirini asiyor ({max_bytes} bayt)."
                )

            target_path.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(info) as source, target_path.open("wb") as destination:
                while True:
                    chunk = source.read(1024 * 1024)
                    if not chunk:
                        break
                    written_total += len(chunk)
                    if written_total > max_bytes:
                        raise UpdateError(
                            f"Guncelleme paketi acildiginda boyut siniri asildi ({max_bytes} bayt)."
                        )
                    destination.write(chunk)
            extracted_paths.append(target_path)

    return extracted_paths


def append_update_log(log_path: Path | None, message: str) -> None:
    """Append ISO-8601 UTC log line to apply_update.log."""
    if log_path is None:
        return
    timestamp = datetime.now(timezone.utc).isoformat()
    try:
        log_file_path = Path(log_path)
        log_file_path.parent.mkdir(parents=True, exist_ok=True)
        with log_file_path.open("a", encoding="utf-8") as log_file:
            log_file.write(f"{timestamp} {message}\n")
    except OSError:
        logger.warning("Guncelleme logu yazilamadi: %s", message)
