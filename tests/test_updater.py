"""Comprehensive unit tests for HYDRO-grade update management & Ed25519 signing."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import ssl
import stat
import sys
import urllib.error
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from core import updater
from scripts import update_signing


def _make_keypair(tmp_path: Path, name: str = "signing.pem") -> tuple[Path, str]:
    key_path = tmp_path / name
    stdout_buf = io.StringIO()
    with patch.object(sys, "stdout", stdout_buf):
        rc = update_signing.main(["generate", "--out", str(key_path)])
    assert rc == 0
    pub_b64 = stdout_buf.getvalue().strip().splitlines()[-1].strip()
    return key_path, pub_b64


class TestVersionAssetContextAndUrls:
    def test_parse_version_variants(self):
        assert updater.parse_version("v2.5.0") == (2, 5, 0)
        assert updater.parse_version("2.5") == (2, 5, 0)
        assert updater.parse_version("invalid") == (0, 0, 0)

    def test_is_allowed_url(self):
        assert updater.is_allowed_url("https://github.com/SLedgehammer-dev12/PSV_Sizing_Suite/releases/download/v2.5.0/app.zip")
        assert updater.is_allowed_url("https://objects.githubusercontent.com/some/path")
        assert updater.is_allowed_url("https://api.github.com/repos/a/b/releases/latest", allow_api=True)
        assert not updater.is_allowed_url("https://api.github.com/repos/a/b/releases/latest", allow_api=False)
        assert not updater.is_allowed_url("http://github.com/a/b/app.zip")
        assert not updater.is_allowed_url("https://evil.example.com/app.zip")

    def test_select_asset(self):
        assets = [
            {"name": "PSV_Sizing_Suite_Setup_v2.5.0.exe", "size": 100},
            {"name": "PSV_Sizing_Suite_Desktop_v2.5.0_Windows.zip", "size": 200},
            {"name": "PSV_Sizing_Suite_v2.5.0.dmg", "size": 300},
        ]
        assert updater.select_asset(assets, {"os": "Windows", "is_managed": True})["name"].endswith(".exe")
        assert updater.select_asset(assets, {"os": "Windows", "is_managed": False})["name"].endswith(".zip")
        assert updater.select_asset(assets, {"os": "Darwin", "is_managed": False})["name"].endswith(".dmg")
        assert updater.select_asset(assets, {"os": "Linux", "is_managed": False}) is None

    def test_runtime_context_source(self):
        ctx = updater.get_runtime_context()
        assert ctx.frozen is False
        assert ctx.can_self_update is False


class TestReleaseFetchAndFallbacks:
    def setup_method(self):
        with updater._RELEASE_ETAG_LOCK:
            updater._RELEASE_ETAG_CACHE.clear()

    def test_fetch_release_json_etag_cache_hit(self):
        url = "https://api.github.com/repos/SLedgehammer-dev12/PSV_Sizing_Suite/releases/latest"
        payload = {"tag_name": "v2.6.0", "assets": []}

        mock_resp = MagicMock()
        mock_resp.geturl.return_value = url
        mock_resp.read.return_value = json.dumps(payload).encode("utf-8")
        mock_resp.headers = {"ETag": '"etag-123"'}
        mock_resp.__enter__.return_value = mock_resp
        mock_resp.__exit__.return_value = False

        http_304 = urllib.error.HTTPError(url, 304, "Not Modified", {}, None)

        with patch("urllib.request.urlopen", side_effect=[mock_resp, http_304]) as mock_open:
            first = updater.fetch_release_json(url)
            second = updater.fetch_release_json(url)

        assert first == payload
        assert second == payload
        second_req = mock_open.call_args_list[1].args[0]
        assert second_req.headers.get("If-none-match") == '"etag-123"'

    def test_fetch_release_json_tls_curl_fallback(self, monkeypatch):
        url = "https://api.github.com/repos/SLedgehammer-dev12/PSV_Sizing_Suite/releases/latest"
        payload = {"tag_name": "v2.6.0", "assets": []}
        tls_err = urllib.error.URLError(ssl.SSLCertVerificationError(1, "certificate verify failed"))
        monkeypatch.setattr(sys, "platform", "darwin")

        with patch("urllib.request.urlopen", side_effect=tls_err), \
             patch.object(updater, "_load_json_via_curl", return_value=payload) as mock_curl:
            res = updater.fetch_release_json(url)

        assert res == payload
        mock_curl.assert_called_once()

    def test_fetch_release_json_tls_powershell_fallback_windows(self, monkeypatch):
        url = "https://api.github.com/repos/SLedgehammer-dev12/PSV_Sizing_Suite/releases/latest"
        payload = {"tag_name": "v2.6.0", "assets": []}
        tls_err = urllib.error.URLError(ssl.SSLError("TLS handshake failed"))
        monkeypatch.setattr(sys, "platform", "win32")

        with patch("urllib.request.urlopen", side_effect=tls_err), \
             patch.object(updater, "_load_json_via_powershell", return_value=payload) as mock_ps:
            res = updater.fetch_release_json(url)

        assert res == payload
        mock_ps.assert_called_once()


class TestSha256ResolutionAndVerification:
    def test_resolve_from_api_digest_and_verify(self, tmp_path):
        f = tmp_path / "pkg.zip"
        f.write_bytes(b"hello-psv-update")
        expected = hashlib.sha256(b"hello-psv-update").hexdigest()

        resolved = updater.resolve_expected_sha256(
            "https://github.com/org/repo/releases/download/v1/pkg.zip",
            api_digest=f"sha256:{expected.upper()}",
        )
        assert resolved == expected
        assert updater.verify_sha256(f, resolved) == expected

    def test_resolve_from_sidecar_sha256_txt(self):
        expected = "a" * 64
        sidecar_bytes = f"{expected}  pkg.zip\n".encode("utf-8")

        with patch.object(updater, "download_bytes", return_value=sidecar_bytes) as mock_dl:
            resolved = updater.resolve_expected_sha256(
                "https://github.com/org/repo/releases/download/v1/pkg.zip",
                api_digest=None,
            )
        assert resolved == expected
        mock_dl.assert_called()

    def test_resolve_invalid_sidecar_and_missing(self):
        with patch.object(updater, "download_bytes", return_value=b"not-a-hash  pkg.zip\n"):
            with pytest.raises(updater.UpdateError):
                updater.resolve_expected_sha256(
                    "https://github.com/org/repo/releases/download/v1/pkg.zip",
                    api_digest=None,
                )

        with patch.object(updater, "download_bytes", return_value=None):
            with pytest.raises(updater.UpdateError):
                updater.resolve_expected_sha256(
                    "https://github.com/org/repo/releases/download/v1/pkg.zip",
                    api_digest=None,
                )

    def test_verify_sha256_mismatch(self, tmp_path):
        f = tmp_path / "pkg.zip"
        f.write_bytes(b"original")
        with pytest.raises(updater.UpdateError, match="SHA256 uyusmazligi"):
            updater.verify_sha256(f, "0" * 64)


class TestSigningCliAndEd25519Policy:
    def test_cli_generate_sign_verify_fingerprint_checksum(self, tmp_path):
        key_path, pub_b64 = _make_keypair(tmp_path)
        assert len(base64.b64decode(pub_b64)) == 32

        artifact = tmp_path / "PSV_Sizing_Suite_v2.6.0.zip"
        artifact.write_bytes(b"release-archive-bytes")

        assert update_signing.main(
            ["sign", str(artifact), "--key", str(key_path), "--sha256"]
        ) == 0
        sig_path = artifact.with_name(f"{artifact.name}.sig")
        sha_path = artifact.with_name(f"{artifact.name}.sha256.txt")
        assert sig_path.is_file()
        assert sha_path.is_file()
        assert hashlib.sha256(b"release-archive-bytes").hexdigest() in sha_path.read_text()

        assert update_signing.main(
            ["verify", str(artifact), "--pubkey", pub_b64]
        ) == 0
        assert update_signing.main(
            ["fingerprint", "--pubkey", pub_b64]
        ) == 0

        # Tampered artifact must fail verification
        artifact.write_bytes(b"tampered-bytes")
        assert update_signing.main(
            ["verify", str(artifact), "--pubkey", pub_b64]
        ) == 1

    def test_verify_downloaded_asset_ed25519_modes(self, tmp_path, monkeypatch):
        key_path, pub_b64 = _make_keypair(tmp_path)
        artifact = tmp_path / "installer.exe"
        payload = b"MZ" + b"\x00" * 128
        artifact.write_bytes(payload)
        digest = hashlib.sha256(payload).hexdigest()
        url = "https://github.com/org/repo/releases/download/v2.6.0/installer.exe"

        assert update_signing.main(["sign", str(artifact), "--key", str(key_path)]) == 0
        sig_bytes = artifact.with_name(f"{artifact.name}.sig").read_bytes()

        monkeypatch.setenv(updater.SIGNATURE_ENV_PUBKEY, pub_b64)
        monkeypatch.delenv(updater.SIGNATURE_ENV_ALLOW_UNSIGNED, raising=False)
        monkeypatch.delenv(updater.SIGNATURE_ENV_REQUIRED, raising=False)

        # 1. Valid SHA-256 + valid Ed25519 .sig
        with patch.object(updater, "_download_signature", return_value=sig_bytes):
            res = updater.verify_downloaded_asset(artifact, url, api_digest=digest)
        assert res["signature_verified"] is True
        assert res["sha256"] == digest

        # 2. Tampered .sig or wrong pubkey -> fail closed
        other_key, other_pub = _make_keypair(tmp_path, name="other.pem")
        monkeypatch.setenv(updater.SIGNATURE_ENV_PUBKEY, other_pub)
        with patch.object(updater, "_download_signature", return_value=sig_bytes):
            with pytest.raises(updater.UpdateError, match="Imza dogrulamasi basarisiz"):
                updater.verify_downloaded_asset(artifact, url, api_digest=digest)

        # 3. Missing .sig when pubkey configured -> fail closed
        monkeypatch.setenv(updater.SIGNATURE_ENV_PUBKEY, pub_b64)
        with patch.object(updater, "_download_signature", return_value=None):
            with pytest.raises(updater.UpdateError, match="imza dosyasi bulunamadi"):
                updater.verify_downloaded_asset(artifact, url, api_digest=digest)

        # 4. Missing .sig with PSV_ALLOW_UNSIGNED_UPDATE=1 -> allowed with warning status
        monkeypatch.setenv(updater.SIGNATURE_ENV_ALLOW_UNSIGNED, "1")
        with patch.object(updater, "_download_signature", return_value=None):
            res = updater.verify_downloaded_asset(artifact, url, api_digest=digest)
        assert res["signature_verified"] is False

        # 5. PSV_REQUIRE_SIGNATURE=1 with empty pubkey -> fail closed
        monkeypatch.delenv(updater.SIGNATURE_ENV_ALLOW_UNSIGNED, raising=False)
        monkeypatch.delenv(updater.SIGNATURE_ENV_PUBKEY, raising=False)
        monkeypatch.setenv(updater.SIGNATURE_ENV_REQUIRED, "1")
        with pytest.raises(updater.UpdateError, match="public key yapilandirilmamis"):
            updater.verify_downloaded_asset(artifact, url, api_digest=digest)

    def test_decode_signature_blob_formats(self):
        raw64 = b"\xab" * 64
        assert updater.decode_signature_blob(raw64) == raw64
        b64 = base64.b64encode(raw64)
        assert updater.decode_signature_blob(b64) == raw64

        minisign_payload = base64.b64encode(b"Ed" + b"\x01" * 8 + raw64)
        minisign_text = b"untrusted comment: sig\n" + minisign_payload + b"\n"
        assert updater.decode_signature_blob(minisign_text) == raw64


class TestSafeZipExtractionAndLog:
    def test_safe_extract_zip_valid(self, tmp_path):
        zpath = tmp_path / "ok.zip"
        with zipfile.ZipFile(zpath, "w") as zf:
            zf.writestr("app/hello.txt", "hello")
        out = tmp_path / "out"
        extracted = updater.safe_extract_zip(zpath, out)
        assert (out / "app" / "hello.txt").read_text() == "hello"
        assert len(extracted) == 1

    def test_safe_extract_zip_blocks_zip_slip(self, tmp_path):
        zpath = tmp_path / "slip.zip"
        with zipfile.ZipFile(zpath, "w") as zf:
            zf.writestr("../../evil.txt", "pwn")
        with pytest.raises(updater.UpdateError, match="Unsafe zip member path"):
            updater.safe_extract_zip(zpath, tmp_path / "out")

    def test_safe_extract_zip_blocks_symlink(self, tmp_path):
        zpath = tmp_path / "symlink.zip"
        with zipfile.ZipFile(zpath, "w") as zf:
            info = zipfile.ZipInfo("link.txt")
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            zf.writestr(info, "/etc/passwd")
        with pytest.raises(updater.UpdateError, match="sembolik baglanti"):
            updater.safe_extract_zip(zpath, tmp_path / "out")

    def test_safe_extract_zip_blocks_zip_bombs(self, tmp_path):
        # Exceed max_bytes
        zpath = tmp_path / "bytes.zip"
        with zipfile.ZipFile(zpath, "w") as zf:
            zf.writestr("big.bin", b"A" * 1024)
        with pytest.raises(updater.UpdateError, match="boyut siniri"):
            updater.safe_extract_zip(zpath, tmp_path / "out1", max_bytes=100)

        # Exceed max_files
        fpath = tmp_path / "files.zip"
        with zipfile.ZipFile(fpath, "w") as zf:
            for idx in range(5):
                zf.writestr(f"f{idx}.txt", "x")
        with pytest.raises(updater.UpdateError, match="cok fazla dosya"):
            updater.safe_extract_zip(fpath, tmp_path / "out2", max_files=3)

        # Exceed max_ratio
        rpath = tmp_path / "ratio.zip"
        with zipfile.ZipFile(rpath, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("zeros.bin", b"\x00" * 50000)
        with pytest.raises(updater.UpdateError, match="sikistirma oranina"):
            updater.safe_extract_zip(rpath, tmp_path / "out3", max_ratio=5)

    def test_append_update_log(self, tmp_path):
        log_file = tmp_path / "logs" / updater.UPDATE_LOG_NAME
        updater.append_update_log(log_file, "Update test entry")
        content = log_file.read_text(encoding="utf-8")
        assert "Update test entry" in content
        assert "T" in content
