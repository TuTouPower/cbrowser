"""t0370 regression guards: legacy asset removal, unified lock deps, and self-contained core/zygote execution."""

from __future__ import annotations

import ast
import importlib.metadata
import os
import subprocess
import sys
import sysconfig
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
BACKEND_SRC = REPO_ROOT / "src" / "backend"


def _parsed_requirements_versions(path: Path) -> dict[str, str]:
    versions: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        no_comment = raw.split("#", 1)[0].strip()
        if not no_comment:
            continue
        if ";" in no_comment:
            line, marker = (part.strip() for part in no_comment.split(";", 1))
            if "sys_platform == 'win32'" in marker and sys.platform != "win32":
                continue
            if "sys_platform == 'darwin'" in marker and sys.platform != "darwin":
                continue
        else:
            line = no_comment
        if "==" not in line:
            continue
        name, ver = line.split("==", 1)
        canonical = name.split("[", 1)[0].strip().lower().replace("_", "-")
        versions[canonical] = ver.strip()
    return versions


def _distribution_top_levels(locked_dists: set[str]) -> set[str]:
    """Resolve importable top-level package/module names strictly from locked distributions."""
    normalized_locked = {d.lower().replace("_", "-") for d in locked_dists}
    top_levels: set[str] = set()
    for mod, dists in importlib.metadata.packages_distributions().items():
        if any(d.lower().replace("_", "-") in normalized_locked for d in dists):
            top_levels.add(mod)
    for dist_name in normalized_locked:
        dist = importlib.metadata.distribution(dist_name)
        for rel in dist.files or ():
            head = rel.parts[0]
            if head.endswith(".dist-info") or head == "__pycache__":
                continue
            mod_name = head.split(".", 1)[0] if head.endswith((".py", ".so", ".pyd")) else head
            if mod_name.isidentifier():
                top_levels.add(mod_name)
    return top_levels


def _build_allowlist_site_dir(target_dir: Path, req_path: Path) -> tuple[Path, dict[str, str]]:
    """Materialize a minimal site-packages tree containing ONLY distributions locked in ``req_path``."""
    target_dir.mkdir(parents=True, exist_ok=True)
    locked = _parsed_requirements_versions(req_path)
    purelib = Path(sysconfig.get_path("purelib"))
    platlib = Path(sysconfig.get_path("platlib"))
    src_roots = [purelib] if platlib == purelib else [purelib, platlib]

    allowed_entries: set[str] = set()
    for dist_name, expected_ver in locked.items():
        dist = importlib.metadata.distribution(dist_name)
        assert dist.version == expected_ver, f"{dist_name}: installed {dist.version} != locked {expected_ver}"
        for rel in dist.files or ():
            head = rel.parts[0]
            if head != ".." and not head.startswith("__"):
                allowed_entries.add(head)
        top_txt = dist.read_text("top_level.txt")
        if top_txt:
            for item in top_txt.splitlines():
                item = item.strip()
                if item:
                    allowed_entries.add(item)

    for entry_name in sorted(allowed_entries):
        dest = target_dir / entry_name
        if dest.exists() or dest.is_symlink():
            continue
        for src_root in src_roots:
            for cand in (src_root / entry_name, src_root / f"{entry_name}.py"):
                if cand.exists():
                    link_dest = target_dir / cand.name
                    if not link_dest.exists():
                        os.symlink(cand, link_dest)
                    break
            else:
                # Extension modules may live as name.cpython-315-darwin.so
                matches = sorted(src_root.glob(f"{entry_name}.*.so"))
                for so_cand in matches:
                    link_dest = target_dir / so_cand.name
                    if not link_dest.exists():
                        os.symlink(so_cand, link_dest)
                continue
            break
    return target_dir, locked


def test_retired_legacy_modules_configs_scripts_and_schemas_are_absent() -> None:
    retired_paths = [
        REPO_ROOT / "compose.yaml",
        REPO_ROOT / "install.sh",
        REPO_ROOT / "config" / "caddy",
        REPO_ROOT / "config" / "docker" / "api_runtime",
        REPO_ROOT / "config" / "docker" / "browser_runtime",
        REPO_ROOT / "config" / "docker" / "caddy_runtime",
        REPO_ROOT / "config" / "docker" / "automation_probe",
        REPO_ROOT / "schemas" / "runtime",
        REPO_ROOT / "schemas" / "stream",
        BACKEND_SRC / "cbrowser" / "auth",
        BACKEND_SRC / "cbrowser" / "domain",
        BACKEND_SRC / "cbrowser" / "fingerprint_verification",
        BACKEND_SRC / "cbrowser" / "network_config.py",
        BACKEND_SRC / "cbrowser" / "network_config_cli.py",
        BACKEND_SRC / "cbrowser" / "preview.py",
        BACKEND_SRC / "cbrowser" / "runtime_event_log.py",
        BACKEND_SRC / "cbrowser" / "secret_files.py",
        BACKEND_SRC / "cbrowser" / "service_errors.py",
        BACKEND_SRC / "cbrowser" / "udp_mux.py",
        BACKEND_SRC / "cbrowser" / "next_core" / "migration_pipeline.py",
        BACKEND_SRC / "cbrowser" / "shared" / "state_protocol.py",
        BACKEND_SRC / "cbrowser" / "shared" / "viewer_grants.py",
        BACKEND_SRC / "cbrowser" / "shared" / "egress.py",
        REPO_ROOT / "scripts" / "deploy.sh",
        REPO_ROOT / "scripts" / "cutover_clean_slate.py",
        REPO_ROOT / "scripts" / "export_state_protocol.py",
        REPO_ROOT / "scripts" / "restore_point.py",
        REPO_ROOT / "scripts" / "verify_image_packages.py",
        REPO_ROOT / "scripts" / "run_automation_probe.sh",
        REPO_ROOT / "tests" / "fixtures" / "automation_probe",
        REPO_ROOT / "tests" / "fixtures" / "gateway_probe",
        REPO_ROOT / "tests" / "fixtures" / "runtime_probe",
        REPO_ROOT / "tests" / "fixtures" / "stream_probe",
        REPO_ROOT / "tests" / "fixtures" / "supervisor_recovery_probe",
        REPO_ROOT / "tests" / "fixtures" / "supervisor_resource_probe",
        REPO_ROOT / "tests" / "fixtures" / "docker_doubles.py",
        REPO_ROOT / "tests" / "fixtures" / "e2e_volumes.py",
    ]
    leftovers = [str(p.relative_to(REPO_ROOT)) for p in retired_paths if p.exists()]
    assert leftovers == [], f"retired assets still present: {leftovers}"

    retained = [
        REPO_ROOT / "compose.core.yaml",
        REPO_ROOT / "config" / "docker" / "single_core" / "requirements.core.txt",
        REPO_ROOT / "config" / "docker" / "single_core" / "requirements.zygote.txt",
        REPO_ROOT / "schemas" / "openapi" / "cbrowser_v1.json",
        BACKEND_SRC / "cbrowser" / "engine_artifacts.py",
        BACKEND_SRC / "cbrowser" / "redact.py",
        BACKEND_SRC / "cbrowser" / "extensions" / "manifest.py",
        BACKEND_SRC / "cbrowser" / "font_sets" / "manifest.py",
        BACKEND_SRC / "cbrowser" / "shared" / "atomic_write.py",
        BACKEND_SRC / "cbrowser" / "shared" / "endpoints.py",
        BACKEND_SRC / "cbrowser" / "shared" / "error_response.py",
    ]
    missing = [str(p.relative_to(REPO_ROOT)) for p in retained if not p.is_file()]
    assert missing == [], f"retained assets missing: {missing}"


def test_default_https_port_consolidated_in_next_core_and_mihomo_uses_plain_http() -> None:
    from cbrowser.next_core import DEFAULT_HTTPS_PORT
    from cbrowser.next_core.state_store import DEFAULT_HTTPS_PORT as STATE_PORT
    import scripts.import_mihomo_proxies as mihomo

    assert DEFAULT_HTTPS_PORT == 56661
    assert STATE_PORT == 56661
    assert mihomo.DEFAULT_API_BASE == "http://127.0.0.1:56661"


def test_all_surviving_scripts_and_backend_modules_parse_and_resolve_internal_imports() -> None:
    stdlib = set(sys.stdlib_module_names)
    core_pkgs = set(_parsed_requirements_versions(REPO_ROOT / "config" / "docker" / "single_core" / "requirements.core.txt"))
    gate_pkgs = set(_parsed_requirements_versions(REPO_ROOT / "scripts" / "gate-requirements.txt"))
    core_third_party = _distribution_top_levels(core_pkgs)
    gate_third_party = _distribution_top_levels(gate_pkgs)
    assert "PIL" not in core_third_party and "PIL" not in gate_third_party

    def _module_exists(mod_name: str, origin_file: Path) -> bool:
        top = mod_name.split(".")[0]
        if top in stdlib:
            return True
        if origin_file.is_relative_to(BACKEND_SRC):
            # Strict core surface; only engine_artifacts.verify_cloakbrowser_wrapper intentionally imports cloakbrowser lazily.
            allowed_tp = core_third_party | ({"cloakbrowser"} if origin_file.name == "engine_artifacts.py" else set())
            if top in allowed_tp:
                return True
            if top == "cbrowser":
                rel = Path(*mod_name.split("."))
                return (BACKEND_SRC / f"{rel}.py").is_file() or (BACKEND_SRC / rel / "__init__.py").is_file()
            return False
        if top in gate_third_party:
            return True
        if top == "cbrowser":
            rel = Path(*mod_name.split("."))
            return (BACKEND_SRC / f"{rel}.py").is_file() or (BACKEND_SRC / rel / "__init__.py").is_file()
        if top == "scripts":
            rel = Path(*mod_name.split("."))
            return (REPO_ROOT / f"{rel}.py").is_file() or (REPO_ROOT / rel / "__init__.py").is_file()
        if origin_file.name == "gate_evidence_manifest.py" and top == "e2e_env":
            return (REPO_ROOT / "tests" / "fixtures" / "e2e_env.py").is_file()
        return False

    errors: list[str] = []
    for folder in (BACKEND_SRC / "cbrowser", REPO_ROOT / "scripts"):
        for pyfile in sorted(folder.rglob("*.py")):
            tree = ast.parse(pyfile.read_text(encoding="utf-8"), filename=str(pyfile))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        if not _module_exists(alias.name, pyfile):
                            errors.append(f"{pyfile.relative_to(REPO_ROOT)}:{node.lineno}: missing {alias.name}")
                elif isinstance(node, ast.ImportFrom):
                    if node.level > 0:
                        if pyfile.is_relative_to(BACKEND_SRC):
                            parts = pyfile.relative_to(BACKEND_SRC).with_suffix("").parts[: -node.level]
                            if node.module:
                                base = ".".join((*parts, node.module))
                                if not _module_exists(base, pyfile):
                                    errors.append(f"{pyfile.relative_to(REPO_ROOT)}:{node.lineno}: missing relative {base}")
                            else:
                                pkg_base = ".".join(parts)
                                for alias in node.names:
                                    target = f"{pkg_base}.{alias.name}" if pkg_base else alias.name
                                    if not _module_exists(target, pyfile):
                                        errors.append(f"{pyfile.relative_to(REPO_ROOT)}:{node.lineno}: missing relative {target}")
                    elif node.module and not _module_exists(node.module, pyfile):
                        errors.append(f"{pyfile.relative_to(REPO_ROOT)}:{node.lineno}: missing {node.module}")
    assert errors == [], "\n".join(errors)


def test_core_and_zygote_execution_self_contained_against_locked_requirements(tmp_path: Path) -> None:
    """Run in `python -I` with isolated site-packages built strictly from requirements.core.txt and requirements.zygote.txt."""
    core_req = REPO_ROOT / "config" / "docker" / "single_core" / "requirements.core.txt"
    zygote_req = REPO_ROOT / "config" / "docker" / "single_core" / "requirements.zygote.txt"
    core_site, locked_core = _build_allowlist_site_dir(tmp_path / "iso_core_site", core_req)
    zygote_site, locked_zygote = _build_allowlist_site_dir(tmp_path / "iso_zygote_site", zygote_req)

    drop_site_paths = {sysconfig.get_path("purelib"), sysconfig.get_path("platlib")}
    probe_core = f"""
import base64, os, pathlib, sys
sys.path = [p for p in sys.path if p not in {drop_site_paths!r}]
sys.path.insert(0, {str(core_site)!r})
sys.path.insert(0, {str(BACKEND_SRC)!r})

# Gate-only / retired distributions must be genuinely unimportable
for forbidden in ("cloakbrowser", "playwright", "docker", "pytest", "fastapi", "pydantic", "sqlalchemy"):
    try:
        __import__(forbidden)
        raise AssertionError(f"non-core distribution unexpectedly importable: {{forbidden}}")
    except ModuleNotFoundError:
        pass

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
import uvicorn
from cbrowser import chrome_host_crypto, engine_artifacts
from cbrowser.next_core import DEFAULT_HTTPS_PORT, create_asgi_app
from cbrowser.next_core.cli import main as cli_main

os.environ.pop("CBROWSER_ALLOWED_ORIGIN", None)
data_root = pathlib.Path({str(tmp_path / "core_data")!r})
pw_file = data_root / "admin_password"
pw_file.parent.mkdir(parents=True, exist_ok=True)
pw_file.write_text("pw-secret", encoding="utf-8")
assert cli_main(["issue-automation-token", "--data-root", str(data_root), "--admin-password-file", str(pw_file)]) == 0
app = create_asgi_app(data_root=data_root, admin_credential="pw-secret")
try:
    assert app.hub.allowed_origins == {{f"http://127.0.0.1:{{DEFAULT_HTTPS_PORT}}", f"http://localhost:{{DEFAULT_HTTPS_PORT}}"}}
    assert uvicorn.__version__ == {locked_core["uvicorn"]!r}
finally:
    app.hub.store.close()

priv = Ed25519PrivateKey.generate()
pub_raw = priv.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
payload = b"sha256sum-manifest-payload"
sig_b64 = base64.b64encode(priv.sign(payload)).decode("ascii")
engine_artifacts.verify_signed_manifest_ed25519(
    payload, sig_b64, pubkeys=(base64.b64encode(pub_raw).decode("ascii"),)
)

key = b"\\x01" * 16
iv = b" " * 16
plaintext = b"secret-cookie-value"
pad = 16 - (len(plaintext) % 16)
enc = Cipher(algorithms.AES(key), modes.CBC(iv)).encryptor()
ciphertext = enc.update(plaintext + bytes([pad] * pad)) + enc.finalize()
assert chrome_host_crypto._aes_cbc_decrypt_cryptography(ciphertext, key, iv) == plaintext
"""
    res_core = subprocess.run([sys.executable, "-I", "-c", probe_core], capture_output=True, text=True, check=False)
    assert res_core.returncode == 0, res_core.stdout + res_core.stderr

    probe_zygote = f"""
import sys
sys.path = [p for p in sys.path if p not in {drop_site_paths!r}]
sys.path.insert(0, {str(zygote_site)!r})
sys.path.insert(0, {str(BACKEND_SRC)!r})

for forbidden in ("uvicorn", "httpx", "geoip2", "cryptography", "cloakbrowser", "pytest"):
    try:
        __import__(forbidden)
        raise AssertionError(f"non-zygote distribution unexpectedly importable: {{forbidden}}")
    except ModuleNotFoundError:
        pass

import websockets
from cbrowser.next_core import guest_daemon
assert callable(guest_daemon.encode_rgba_to_png)
assert websockets.__version__ == {locked_zygote["websockets"]!r}
"""
    res_zygote = subprocess.run([sys.executable, "-I", "-c", probe_zygote], capture_output=True, text=True, check=False)
    assert res_zygote.returncode == 0, res_zygote.stdout + res_zygote.stderr


def test_locked_requirements_contain_core_and_zygote_runtime_packages() -> None:
    reqs = set(_parsed_requirements_versions(REPO_ROOT / "config" / "docker" / "single_core" / "requirements.core.txt"))
    assert {"uvicorn", "httpx", "geoip2", "websockets", "cryptography"} <= reqs
    zygote_reqs = set(_parsed_requirements_versions(REPO_ROOT / "config" / "docker" / "single_core" / "requirements.zygote.txt"))
    assert zygote_reqs == {"websockets"}
