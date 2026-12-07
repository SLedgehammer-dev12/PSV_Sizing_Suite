#!/usr/bin/env python3
"""Ed25519 key management, SHA-256 checksum, and detached signature CLI for PSV Sizing Suite.

Subcommands:
    generate     Generate an Ed25519 signing keypair (~/.config/psv_sizing_suite/update_signing_key.pem)
    sign         Create <file>.sig (base64 64-byte Ed25519 signature) and optionally .sha256.txt
    verify       Verify <file> against <file>.sig using an Ed25519 public key or private key
    fingerprint  Print base64 public key and SHA-256 fingerprint
    checksum     Create <file>.sha256.txt (<hex>  <basename>)

Private keys are NEVER written inside the repository. Override key location or
supply key material via ``--key`` or ``PSV_UPDATE_SIGNING_KEY``.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import os
from pathlib import Path
import re
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

DEFAULT_KEY_PATH = Path.home() / ".config" / "psv_sizing_suite" / "update_signing_key.pem"
KEY_ENV_NAME = "PSV_UPDATE_SIGNING_KEY"
SIGNATURE_SUFFIX = ".sig"
CHECKSUM_SUFFIX = ".sha256.txt"
SIGNATURE_BYTES = 64
PUBLIC_KEY_BYTES = 32


class SigningError(RuntimeError):
    """User-facing signing/verification error."""


def _crypto():
    try:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import (
            Ed25519PrivateKey,
            Ed25519PublicKey,
        )
    except ImportError as exc:  # pragma: no cover
        raise SigningError(
            "'cryptography' paketi gerekli. Kurmak icin: python -m pip install cryptography"
        ) from exc
    return serialization, Ed25519PrivateKey, Ed25519PublicKey


def public_key_bytes(private_key) -> bytes:
    serialization, _, _ = _crypto()
    return private_key.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )


def fingerprint(public_bytes: bytes) -> str:
    digest = hashlib.sha256(public_bytes).hexdigest().upper()
    return ":".join(digest[i : i + 2] for i in range(0, len(digest), 2))


def encode_public_key(public_bytes: bytes) -> str:
    return base64.b64encode(public_bytes).decode("ascii")


def decode_public_key(material: str) -> bytes:
    from core.updater import decode_public_key as _core_decode_public_key, UpdateError

    try:
        return _core_decode_public_key(material)
    except UpdateError as exc:
        raise SigningError(str(exc)) from exc


def decode_signature_file(raw: bytes) -> bytes:
    from core.updater import decode_signature_blob, UpdateError

    try:
        return decode_signature_blob(raw)
    except UpdateError as exc:
        raise SigningError(str(exc)) from exc


def _load_private_key_material(material: str):
    """Load private key from PEM file path, inline PEM text, 64-hex seed, or base64 seed."""
    serialization, Ed25519PrivateKey, _ = _crypto()
    text = material.strip()
    if not text:
        raise SigningError("Ozel anahtar verisi bos.")

    if "BEGIN PRIVATE KEY" in text or "BEGIN " in text:
        try:
            return serialization.load_pem_private_key(text.encode("utf-8"), password=None)
        except (ValueError, TypeError) as exc:
            raise SigningError("Satir ici PEM ozel anahtari okunamadi.") from exc

    compact = "".join(text.split())
    if re.fullmatch(r"[0-9a-fA-F]{64}", compact):
        return Ed25519PrivateKey.from_private_bytes(bytes.fromhex(compact))
    try:
        decoded = base64.b64decode(compact, validate=True)
        if len(decoded) == 32:
            return Ed25519PrivateKey.from_private_bytes(decoded)
    except (ValueError, TypeError):
        pass

    candidate = Path(text).expanduser()
    if not candidate.is_file():
        raise SigningError(
            f"Ozel anahtar bulunamadi: {candidate}. Once 'generate' calistirin veya --key/{KEY_ENV_NAME} verin."
        )
    try:
        return serialization.load_pem_private_key(candidate.read_bytes(), password=None)
    except (ValueError, TypeError) as exc:
        raise SigningError(f"Ozel anahtar PEM olarak okunamadi: {candidate}") from exc


def resolve_private_key(explicit_key: str | None = None, key_env: str = KEY_ENV_NAME):
    if explicit_key:
        return _load_private_key_material(explicit_key)
    env_val = os.environ.get(key_env, "").strip()
    if env_val:
        return _load_private_key_material(env_val)
    if DEFAULT_KEY_PATH.is_file():
        return _load_private_key_material(str(DEFAULT_KEY_PATH))
    raise SigningError(
        f"Ozel anahtar bulunamadi ({DEFAULT_KEY_PATH}). "
        f"Once 'python3 scripts/update_signing.py generate' calistirin veya --key/{key_env} belirtin."
    )


def resolve_key_output_path(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit).expanduser()
    env_val = os.environ.get(KEY_ENV_NAME, "").strip()
    if env_val and "BEGIN " not in env_val:
        return Path(env_val).expanduser()
    return DEFAULT_KEY_PATH


def write_private_key(path: Path, pem: bytes, *, force: bool) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        try:
            os.chmod(path.parent, 0o700)
        except OSError:
            pass
    if path.exists() and not force:
        raise SigningError(f"Anahtar zaten var: {path} (yeniden uretmek icin --force kullanin).")
    temporary = path.with_name(f".{path.name}.tmp")
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    descriptor = os.open(temporary, flags, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(pem)
        if os.name != "nt":
            os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink(missing_ok=True)
    if os.name != "nt":
        os.chmod(path, 0o600)


def write_sha256_file(artifact: Path) -> Path:
    if not artifact.is_file():
        raise SigningError(f"Checksum dosyasi icin kaynak bulunamadi: {artifact}")
    h = hashlib.sha256()
    with artifact.open("rb") as handle:
        while True:
            chunk = handle.read(65536)
            if not chunk:
                break
            h.update(chunk)
    digest = h.hexdigest().lower()
    out_path = artifact.with_name(f"{artifact.name}{CHECKSUM_SUFFIX}")
    out_path.write_text(f"{digest}  {artifact.name}\n", encoding="utf-8")
    return out_path


def _embedded_public_key() -> str:
    from core.updater import signing_public_key_material

    val = signing_public_key_material()
    if not val:
        raise SigningError(
            "UPDATE_SIGNING_PUBLIC_KEY tanimli degil. --pubkey veya PSV_UPDATE_PUBKEY verin."
        )
    return val


def command_generate(args: argparse.Namespace) -> int:
    serialization, Ed25519PrivateKey, _ = _crypto()
    key_path = resolve_key_output_path(args.out or args.key)

    if key_path.exists() and not args.force:
        print(f"UYARI: Anahtar zaten mevcut: {key_path}", file=sys.stderr)
        private_key = _load_private_key_material(str(key_path))
    else:
        private_key = Ed25519PrivateKey.generate()
        pem = private_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
        write_private_key(key_path, pem, force=bool(args.force))
        print(f"Ozel anahtar yazildi (0600): {key_path}", file=sys.stderr)

    raw_pub = public_key_bytes(private_key)
    print(f"Parmak izi (SHA-256): {fingerprint(raw_pub)}", file=sys.stderr)
    print(encode_public_key(raw_pub))
    return 0


def command_sign(args: argparse.Namespace) -> int:
    private_key = resolve_private_key(args.key, args.key_env)
    for raw_target in args.files:
        artifact = Path(raw_target).expanduser()
        if not artifact.is_file():
            raise SigningError(f"Imzalanacak dosya bulunamadi: {artifact}")
        payload = artifact.read_bytes()
        if not payload:
            raise SigningError(f"Imzalanacak dosya bos: {artifact}")
        signature = private_key.sign(payload)
        sig_path = artifact.with_name(f"{artifact.name}{SIGNATURE_SUFFIX}")
        sig_path.write_text(base64.b64encode(signature).decode("ascii") + "\n", encoding="ascii")
        print(f"Imza yazildi: {sig_path}", file=sys.stderr)
        print(sig_path)
        if args.sha256:
            sha_path = write_sha256_file(artifact)
            print(f"SHA-256 yazildi: {sha_path}", file=sys.stderr)
            print(sha_path)
    return 0


def command_verify(args: argparse.Namespace) -> int:
    _, _, Ed25519PublicKey = _crypto()
    from cryptography.exceptions import InvalidSignature

    artifact = Path(args.file).expanduser()
    if not artifact.is_file():
        raise SigningError(f"Dogrulanacak dosya bulunamadi: {artifact}")
    sig_path = (
        Path(args.sig).expanduser()
        if args.sig
        else artifact.with_name(f"{artifact.name}{SIGNATURE_SUFFIX}")
    )
    if not sig_path.is_file():
        raise SigningError(f"Imza dosyasi bulunamadi: {sig_path}")
    signature = decode_signature_file(sig_path.read_bytes())

    pub_material = args.pubkey or args.public_key
    if pub_material:
        raw_public = decode_public_key(pub_material)
    elif args.key or os.environ.get(KEY_ENV_NAME, "").strip():
        raw_public = public_key_bytes(resolve_private_key(args.key))
    else:
        raw_public = decode_public_key(_embedded_public_key())

    key = Ed25519PublicKey.from_public_bytes(raw_public)
    try:
        key.verify(signature, artifact.read_bytes())
    except InvalidSignature as exc:
        raise SigningError(f"IMZA GECERSIZ: {artifact.name}") from exc
    print(f"OK: {artifact.name} imzasi dogrulandi (parmak izi {fingerprint(raw_public)})")
    return 0


def command_fingerprint(args: argparse.Namespace) -> int:
    pub_material = args.pubkey or args.public_key
    if pub_material:
        raw_public = decode_public_key(pub_material)
    elif args.key or os.environ.get(KEY_ENV_NAME, "").strip() or DEFAULT_KEY_PATH.is_file():
        raw_public = public_key_bytes(resolve_private_key(args.key))
    else:
        raw_public = decode_public_key(_embedded_public_key())
    print(f"Parmak izi (SHA-256): {fingerprint(raw_public)}")
    print(f"Public key (base64): {encode_public_key(raw_public)}")
    return 0


def command_checksum(args: argparse.Namespace) -> int:
    for raw_target in args.files:
        artifact = Path(raw_target).expanduser()
        out_path = write_sha256_file(artifact)
        print(f"SHA-256 yazildi: {out_path}", file=sys.stderr)
        print(out_path)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="PSV Sizing Suite guncelleme paketleri icin Ed25519 ve SHA-256 araci."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    gen = subparsers.add_parser("generate", help="Ed25519 anahtar cifti uretir")
    gen.add_argument("--out", help=f"Ozel anahtar cikti yolu (varsayilan: {DEFAULT_KEY_PATH})")
    gen.add_argument("--key", help="Ozel anahtar cikti yolu (--out ile ayni)")
    gen.add_argument("--force", action="store_true", help="Mevcut anahtarin uzerine yaz")
    gen.set_defaults(handler=command_generate)

    sign = subparsers.add_parser("sign", help="Dosya(lar) icin .sig (ve istege bagli .sha256.txt) uretir")
    sign.add_argument("files", nargs="+", help="Imzalanacak dosya yollari")
    sign.add_argument("--key", help="Ozel anahtar PEM yolu veya materyali")
    sign.add_argument("--key-env", default=KEY_ENV_NAME, help=f"Anahtar ortam degiskeni (varsayilan: {KEY_ENV_NAME})")
    sign.add_argument("--sha256", action="store_true", help="Ayni anda .sha256.txt dosyasi da uret")
    sign.set_defaults(handler=command_sign)

    verify = subparsers.add_parser("verify", help="Detached Ed25519 imzasini dogrular")
    verify.add_argument("file", help="Dogrulanacak dosya")
    verify.add_argument("--sig", help="Imza dosyasi (varsayilan: <file>.sig)")
    verify.add_argument("--pubkey", help="Base64/hex Ed25519 public key")
    verify.add_argument("--public-key", help="Base64/hex Ed25519 public key")
    verify.add_argument("--key", help="Ozel anahtar yolu (public key turetilir)")
    verify.set_defaults(handler=command_verify)

    fp = subparsers.add_parser("fingerprint", help="Public key ve SHA-256 parmak izini yazdirir")
    fp.add_argument("--key", help="Ozel anahtar yolu")
    fp.add_argument("--pubkey", help="Base64/hex Ed25519 public key")
    fp.add_argument("--public-key", help="Base64/hex Ed25519 public key")
    fp.set_defaults(handler=command_fingerprint)

    csum = subparsers.add_parser("checksum", help="Dosya(lar) icin .sha256.txt olusturur")
    csum.add_argument("files", nargs="+", help="Ozetlenecek dosya yollari")
    csum.set_defaults(handler=command_checksum)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.handler(args))
    except SigningError as exc:
        print(f"HATA: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:  # pragma: no cover
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
