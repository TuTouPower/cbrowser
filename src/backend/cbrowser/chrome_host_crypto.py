"""macOS Chrome Keychain integration and AES-128-CBC / PBKDF2 record decryption.

Keys and decrypted values stay strictly in-process and are never placed into
command-line arguments, environment variables, logs, or error messages.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import hashlib
import hmac
import subprocess
from dataclasses import dataclass
from typing import Protocol

from .next_core.chrome_import_bundle import (
    REASON_DECRYPT_FAILED,
    REASON_KEY_DENIED,
    REASON_UNSUPPORTED_TYPE,
    ChromeImportError,
)

CHROME_KEYCHAIN_SERVICE = "Chrome Safe Storage"
CHROME_MACOS_SALT = b"saltysalt"
CHROME_MACOS_ITERATIONS = 1003
CHROME_AES_KEY_BYTES = 16
CHROME_AES_IV = b" " * 16
COOKIE_DOMAIN_DIGEST_BYTES = 32


class KeychainDeniedError(ChromeImportError):
    reason = REASON_KEY_DENIED


class RecordDecryptError(ChromeImportError):
    reason = REASON_DECRYPT_FAILED


class KeychainSecretProvider(Protocol):
    """Protocol returning the raw Chrome Safe Storage secret as mutable bytes."""

    def read_secret(self) -> bytearray:
        """Read secret from Keychain or raise KeychainDeniedError."""


@dataclass(frozen=True)
class MacosSecurityKeychainProvider:
    """Explicit single-shot macOS Keychain reader backed by ``/usr/bin/security``."""

    service: str = CHROME_KEYCHAIN_SERVICE
    timeout_seconds: float = 30.0

    def read_secret(self) -> bytearray:
        try:
            proc = subprocess.run(
                ["/usr/bin/security", "find-generic-password", "-w", "-s", self.service],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=self.timeout_seconds,
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise KeychainDeniedError(
                "macOS Keychain unavailable", reason=REASON_KEY_DENIED
            ) from exc
        if proc.returncode != 0:
            raise KeychainDeniedError(
                "macOS Keychain access denied or unavailable", reason=REASON_KEY_DENIED
            )
        secret = bytearray(proc.stdout.rstrip(b"\r\n"))
        if not secret:
            raise KeychainDeniedError(
                "macOS Keychain secret is empty", reason=REASON_KEY_DENIED
            )
        return secret


def wipe_bytearray(buf: bytearray) -> None:
    for idx in range(len(buf)):
        buf[idx] = 0


def derive_macos_chrome_key(secret: bytes | bytearray) -> bytes:
    """Derive the 16-byte AES-128-CBC key from a macOS Chrome Keychain secret."""
    if not secret:
        raise KeychainDeniedError("empty Keychain secret", reason=REASON_KEY_DENIED)
    return hashlib.pbkdf2_hmac(
        "sha1",
        bytes(secret),
        CHROME_MACOS_SALT,
        CHROME_MACOS_ITERATIONS,
        CHROME_AES_KEY_BYTES,
    )


def _aes_cbc_decrypt_cryptography(ciphertext: bytes, key: bytes, iv: bytes) -> bytes | None:
    try:
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    except ImportError:
        return None
    decryptor = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
    padded = decryptor.update(ciphertext) + decryptor.finalize()
    return _strip_pkcs7(padded)


def _aes_cbc_decrypt_commoncrypto(ciphertext: bytes, key: bytes, iv: bytes) -> bytes | None:
    lib_path = ctypes.util.find_library("System")
    if not lib_path:
        return None
    try:
        lib = ctypes.CDLL(lib_path)
        func = lib.CCCrypt
    except (OSError, AttributeError):
        return None
    func.argtypes = [
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_void_p,
        ctypes.c_size_t,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_size_t,
        ctypes.c_void_p,
        ctypes.c_size_t,
        ctypes.POINTER(ctypes.c_size_t),
    ]
    func.restype = ctypes.c_int32
    out = ctypes.create_string_buffer(len(ciphertext) + 16)
    moved = ctypes.c_size_t(0)
    try:
        rc = func(
            1,
            0,
            1,
            key,
            len(key),
            iv,
            ciphertext,
            len(ciphertext),
            out,
            len(out),
            ctypes.byref(moved),
        )
        if rc != 0:
            raise RecordDecryptError("AES-128-CBC decryption failed", reason=REASON_DECRYPT_FAILED)
        return bytes(out.raw[: moved.value])
    finally:
        ctypes.memset(out, 0, len(out))


def _strip_pkcs7(padded: bytes) -> bytes:
    if not padded or len(padded) % 16 != 0:
        raise RecordDecryptError("invalid ciphertext block length", reason=REASON_DECRYPT_FAILED)
    pad = padded[-1]
    if pad < 1 or pad > 16 or not padded.endswith(bytes([pad]) * pad):
        raise RecordDecryptError("invalid PKCS#7 padding", reason=REASON_DECRYPT_FAILED)
    return padded[:-pad]


def aes_128_cbc_decrypt(ciphertext: bytes, key: bytes, iv: bytes = CHROME_AES_IV) -> bytes:
    """Decrypt AES-128-CBC ciphertext in-process without leaking keys to subprocess args."""
    if not ciphertext or len(ciphertext) % 16 != 0:
        raise RecordDecryptError("invalid ciphertext length", reason=REASON_DECRYPT_FAILED)
    plain = _aes_cbc_decrypt_cryptography(ciphertext, key, iv)
    if plain is not None:
        return plain
    plain = _aes_cbc_decrypt_commoncrypto(ciphertext, key, iv)
    if plain is not None:
        return plain
    raise RecordDecryptError("no in-process AES-128-CBC backend available", reason=REASON_DECRYPT_FAILED)


def decrypt_chrome_cookie_value(
    encrypted_value: bytes | bytearray | memoryview | None,
    *,
    host_key: str,
    key: bytes,
    plaintext_value: str = "",
    require_domain_digest: bool = True,
) -> str:
    """Decrypt a Chrome cookie value, enforcing v10 prefix and 32B domain digest rules."""
    if not encrypted_value:
        return plaintext_value
    blob = bytes(encrypted_value)
    prefix = blob[:3]
    if prefix in {b"v11", b"v20"}:
        ver = prefix.decode("ascii", "replace")
        raise RecordDecryptError(
            f"cookie encryption {ver} is not supported by macOS v10 exporter",
            reason=REASON_UNSUPPORTED_TYPE,
        )
    if prefix != b"v10":
        raise RecordDecryptError(
            "unrecognized cookie ciphertext prefix",
            reason=REASON_DECRYPT_FAILED,
        )
    unpadded = aes_128_cbc_decrypt(blob[3:], key)
    if require_domain_digest:
        if len(unpadded) < COOKIE_DOMAIN_DIGEST_BYTES:
            raise RecordDecryptError(
                "cookie plaintext missing 32-byte host digest",
                reason=REASON_DECRYPT_FAILED,
            )
        expected_digest = hashlib.sha256(host_key.encode("utf-8")).digest()
        if not hmac.compare_digest(unpadded[:COOKIE_DOMAIN_DIGEST_BYTES], expected_digest):
            raise RecordDecryptError(
                "cookie domain digest mismatch",
                reason=REASON_DECRYPT_FAILED,
            )
        unpadded = unpadded[COOKIE_DOMAIN_DIGEST_BYTES:]
    try:
        return unpadded.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise RecordDecryptError(
            "decrypted cookie bytes are not valid UTF-8",
            reason=REASON_DECRYPT_FAILED,
        ) from exc


def decrypt_chrome_password_value(
    encrypted_value: bytes | bytearray | memoryview | None,
    *,
    key: bytes,
) -> str:
    """Decrypt a Chrome Login Data password blob (v10; v11/v20 fail explicitly)."""
    if not encrypted_value:
        return ""
    blob = bytes(encrypted_value)
    prefix = blob[:3]
    if prefix in {b"v11", b"v20"}:
        ver = prefix.decode("ascii", "replace")
        raise RecordDecryptError(
            f"password encryption {ver} is not supported by macOS v10 exporter",
            reason=REASON_UNSUPPORTED_TYPE,
        )
    if prefix != b"v10":
        raise RecordDecryptError(
            "unsupported password ciphertext version",
            reason=REASON_DECRYPT_FAILED,
        )
    unpadded = aes_128_cbc_decrypt(blob[3:], key)
    try:
        return unpadded.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise RecordDecryptError(
            "decrypted password bytes are not valid UTF-8",
            reason=REASON_DECRYPT_FAILED,
        ) from exc
