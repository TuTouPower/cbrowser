"""t122: Unify container-mode loopback proxy host rewriting across probe, sandbox launch,
nftables egress compilation, and Docker CLI / Engine API host-gateway mapping.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
import unittest

from cbrowser.next_core import ParsedProxyEndpoint
from cbrowser.next_core.proxy_url_parser import (
    HOST_GATEWAY_HOSTNAME,
    is_loopback_proxy_host,
    resolve_proxy_target_host,
)


class ContainerProxyLoopbackRewriteTest(unittest.TestCase):
    def test_loopback_host_classification_and_container_rewrite_matrix(self) -> None:
        loopback_hosts = (
            "127.0.0.1",
            "127.0.0.2",
            "127.42.99.1",
            "127.255.255.254",
            "localhost",
            "LOCALHOST",
            "LocalHost",
            "localhost.",
            "::1",
            "[::1]",
            "0:0:0:0:0:0:0:1",
            "::ffff:127.0.0.1",
        )
        for host in loopback_hosts:
            with self.subTest(host=host):
                self.assertTrue(is_loopback_proxy_host(host))
                self.assertEqual(
                    resolve_proxy_target_host(host, container_mode=True),
                    HOST_GATEWAY_HOSTNAME,
                )
                self.assertEqual(
                    resolve_proxy_target_host(host, container_mode=False),
                    host,
                )

        non_loopback_hosts = (
            "192.168.1.10",
            "10.0.0.5",
            "172.16.0.1",
            "203.0.113.8",
            "proxy.example.com",
            "2001:db8::1",
        )
        for host in non_loopback_hosts:
            with self.subTest(host=host):
                self.assertFalse(is_loopback_proxy_host(host))
                self.assertEqual(
                    resolve_proxy_target_host(host, container_mode=True),
                    host,
                )
                self.assertEqual(
                    resolve_proxy_target_host(host, container_mode=False),
                    host,
                )

        v6_ep = ParsedProxyEndpoint("socks5", "::1", 21062, "acct", None)
        rewritten = v6_ep.for_runtime(container_mode=True)
        self.assertEqual(rewritten.host, HOST_GATEWAY_HOSTNAME)
        self.assertEqual(rewritten.full_proxy_url(), f"socks5://acct@{HOST_GATEWAY_HOSTNAME}:21062")
        untouched = v6_ep.for_runtime(container_mode=False)
        self.assertEqual(untouched.full_proxy_url(), "socks5://acct@[::1]:21062")

    def test_sandbox_coordinator_loopback_rewrite_and_docker_extra_hosts_symmetry(self) -> None:
        import asyncio
        import tempfile
        from urllib.parse import urlparse
        from cbrowser.next_core import (
            AuthoritativeStateStore,
            CowSnapshotStore,
            DockerSandboxBackend,
            SealedAssetVault,
            ZygoteSandboxCoordinator,
        )

        class RecordingBackend:
            def __init__(self, *, is_container: bool) -> None:
                self.is_container_backend = is_container
                self.spawned_urls: dict[str, str | None] = {}

            async def spawn(self, prof: Any, spec: Any, *, proxy_url: str | None = None) -> Any:
                self.spawned_urls[prof.profile_id] = proxy_url
                return {"id": prof.profile_id}

            async def stop(self, profile_id: str, handle: Any, *, max_wait_sec: float = 15.0) -> None:
                return None

            async def refresh_egress(self, profile_id: str, handle: Any, rules: Any) -> None:
                return None

            async def forward_input(self, profile_id: str, handle: Any, event: Any) -> None:
                return None

            async def capture_preview(self, profile_id: str, handle: Any) -> bytes | None:
                return None

            async def read_pending_write_bytes(self, profile_id: str, handle: Any) -> int | None:
                return 0

            def subscribe_frames(self, profile_id: str) -> Any:
                return asyncio.Queue()

            def unsubscribe_frames(self, profile_id: str, queue: Any) -> None:
                return None

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = AuthoritativeStateStore(root / "state")
            snaps = CowSnapshotStore(root / "storage")
            vault = SealedAssetVault(root / "vault")
            try:
                fsrc = root / "fonts"
                fsrc.mkdir()
                (fsrc / "SegoeUI.ttf").write_bytes(b"TTF" * 32)
                font_id = vault.import_and_seal_directory(
                    asset_kind="font_set",
                    source_dir=fsrc,
                    platform="windows",
                ).asset_id

                dns_queries: list[str] = []
                c_backend = RecordingBackend(is_container=True)
                c_coord = ZygoteSandboxCoordinator(
                    store,
                    snaps,
                    vault,
                    dns_resolver=lambda h: (
                        dns_queries.append(h)
                        or (("192.168.65.254",) if h == HOST_GATEWAY_HOSTNAME else (h,))
                    ),
                    backend=c_backend,
                )

                for idx, (raw_host, port, expected_host) in enumerate(
                    (
                        ("127.0.0.1", 21001, HOST_GATEWAY_HOSTNAME),
                        ("LOCALHOST", 21002, HOST_GATEWAY_HOSTNAME),
                        ("::1", 21003, HOST_GATEWAY_HOSTNAME),
                        ("127.99.0.1", 21004, HOST_GATEWAY_HOSTNAME),
                        ("10.20.30.40", 21005, "10.20.30.40"),
                        ("node.proxy.example", 21006, "node.proxy.example"),
                    )
                ):
                    dns_queries.clear()
                    prx = store.upsert_proxy(scheme="http", host=raw_host, port=port)
                    prof = store.create_profile(
                        name=f"Container-{idx}",
                        proxy_id=prx.proxy_id,
                        font_set_id=font_id,
                    )
                    spec = asyncio.run(c_coord.start_profile(prof.profile_id))
                    self.assertEqual(dns_queries, [expected_host])
                    spawn_url = c_backend.spawned_urls[prof.profile_id]
                    assert spawn_url is not None
                    self.assertEqual(urlparse(spawn_url).hostname, expected_host)
                    expected_ip = "192.168.65.254" if expected_host == HOST_GATEWAY_HOSTNAME else expected_host
                    self.assertEqual(spec.egress_rules.allowed_endpoints, ((expected_ip, port),))

                # Non-container backend preserves loopback host directly
                l_dns: list[str] = []
                l_backend = RecordingBackend(is_container=False)
                l_coord = ZygoteSandboxCoordinator(
                    store,
                    snaps,
                    vault,
                    dns_resolver=lambda h: (l_dns.append(h) or ("127.0.0.1",)),
                    backend=l_backend,
                )
                l_prx = store.upsert_proxy(scheme="http", host="127.0.0.1", port=7890)
                l_prof = store.create_profile(
                    name="LocalDirect",
                    proxy_id=l_prx.proxy_id,
                    font_set_id=font_id,
                )
                l_spec = asyncio.run(l_coord.start_profile(l_prof.profile_id))
                self.assertEqual(l_dns, ["127.0.0.1"])
                self.assertEqual(l_backend.spawned_urls[l_prof.profile_id], "http://127.0.0.1:7890")
                self.assertEqual(l_spec.egress_rules.allowed_endpoints, (("127.0.0.1", 7890),))

                # Docker CLI and Engine API extra_hosts symmetry
                docker_cli = DockerSandboxBackend(zygote_image="cbrowser-zygote:test")
                cli_args = docker_cli.build_docker_run_args(
                    l_prof,
                    l_spec,
                    container_name="cbrowser-cs-0001-test",
                    spec_dir=root / "spec",
                    sock_dir=root / "sock",
                )
                expected_mapping = f"{HOST_GATEWAY_HOSTNAME}:host-gateway"
                self.assertIn(f"--add-host={expected_mapping}", cli_args)

                docker_engine = DockerSandboxBackend(
                    zygote_image="cbrowser-zygote:test",
                    storage_volume="vol_storage",
                    vault_volume="vol_vault",
                    runtime_volume="vol_runtime",
                )
                engine_payload = docker_engine._build_engine_container_payload(l_prof, l_spec)
                self.assertIn(expected_mapping, engine_payload["HostConfig"]["ExtraHosts"])
            finally:
                store.close()

    def test_control_hub_probe_container_vs_local_and_persisted_host_invariance(self) -> None:
        import asyncio
        import tempfile
        from urllib.parse import urlparse
        from cbrowser.next_core import IntentAction, create_asgi_app
        from cbrowser.next_core.control_server import _serialize_proxy

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            phrase = "unit-hub-phrase-12345"

            container_seen: list[tuple[str, str | None, int | None, str | None]] = []

            async def record_container_probe(proxy_url: str, _echo_url: str) -> tuple[int, str]:
                parsed = urlparse(proxy_url)
                container_seen.append((parsed.scheme, parsed.hostname, parsed.port, parsed.username))
                return 200, "93.184.216.34"

            c_app = create_asgi_app(
                data_root=root / "container_hub",
                hub_phrase=phrase,
                container_mode=True,
                transport_fetch=record_container_probe,
                geo_resolve=lambda _ip: ("US", "United States", "Seattle"),
            )
            c_hub = c_app.hub
            c_store = c_hub.store
            try:
                p_v4 = c_store.upsert_proxy(scheme="http", host="127.0.0.1", port=21060, username="acct1")
                p_lh = c_store.upsert_proxy(scheme="http", host="LOCALHOST", port=21061)
                p_v6 = c_store.upsert_proxy(scheme="socks5", host="::1", port=21062)
                p_127 = c_store.upsert_proxy(scheme="http", host="127.12.34.56", port=21063)
                p_pub = c_store.upsert_proxy(scheme="http", host="93.184.216.34", port=8080)
                orig_meta = {
                    p.proxy_id: (p.host, p.endpoint_fingerprint)
                    for p in (p_v4, p_lh, p_v6, p_127, p_pub)
                }

                async def _run_container_job() -> None:
                    c_hub.intents.submit(
                        action=IntentAction.PROXY_PROBE,
                        target_ids=list(orig_meta.keys()),
                    )
                    await c_hub.intents.wait_all()

                asyncio.run(_run_container_job())

                for pid, (orig_host, orig_fp) in orig_meta.items():
                    rec = c_store.proxies[pid]
                    self.assertEqual(rec.host, orig_host)
                    self.assertEqual(rec.endpoint_fingerprint, orig_fp)
                    assert rec.observation is not None
                    self.assertEqual(rec.observation.status, "ok")
                    self.assertEqual(rec.observation.endpoint_fingerprint, orig_fp)
                    projected = _serialize_proxy(rec, c_store)
                    self.assertEqual(projected["host"], orig_host)
                    self.assertNotIn(HOST_GATEWAY_HOSTNAME, projected["proxy_url"])

                self.assertEqual(
                    sorted(container_seen, key=lambda x: x[2] or 0),
                    [
                        ("http", "93.184.216.34", 8080, None),
                        ("http", HOST_GATEWAY_HOSTNAME, 21060, "acct1"),
                        ("http", HOST_GATEWAY_HOSTNAME, 21061, None),
                        ("socks5", HOST_GATEWAY_HOSTNAME, 21062, None),
                        ("http", HOST_GATEWAY_HOSTNAME, 21063, None),
                    ],
                )
            finally:
                c_store.close()

            local_seen: list[tuple[str, str | None, int | None]] = []

            async def record_local_probe(proxy_url: str, _echo_url: str) -> tuple[int, str]:
                parsed = urlparse(proxy_url)
                local_seen.append((parsed.scheme, parsed.hostname, parsed.port))
                if parsed.port == 7891:
                    return 200, "127.0.0.1"
                return 200, "93.184.216.34"

            l_app = create_asgi_app(
                data_root=root / "local_hub",
                hub_phrase=phrase,
                container_mode=False,
                transport_fetch=record_local_probe,
                geo_resolve=lambda _ip: ("JP", "Japan", "Tokyo"),
            )
            l_hub = l_app.hub
            l_store = l_hub.store
            try:
                lp1 = l_store.upsert_proxy(scheme="http", host="127.0.0.1", port=7890)
                lp2 = l_store.upsert_proxy(scheme="http", host="LOCALHOST", port=7891)
                lp3 = l_store.upsert_proxy(scheme="http", host="192.168.1.50", port=7892)

                async def _run_local_probes() -> None:
                    for pid in (lp1.proxy_id, lp2.proxy_id, lp3.proxy_id):
                        await l_hub._probe_proxy(pid)

                asyncio.run(_run_local_probes())

                self.assertEqual(
                    local_seen,
                    [
                        ("http", "127.0.0.1", 7890),
                        ("http", "localhost", 7891),
                        ("http", "192.168.1.50", 7892),
                    ],
                )
                assert l_store.proxies[lp1.proxy_id].observation is not None
                self.assertEqual(l_store.proxies[lp1.proxy_id].observation.status, "ok")
                assert l_store.proxies[lp2.proxy_id].observation is not None
                self.assertEqual(l_store.proxies[lp2.proxy_id].observation.status, "failed")
                self.assertEqual(l_store.proxies[lp2.proxy_id].observation.error_code, "invalid_echo_ip")
            finally:
                l_store.close()

    def test_dockerfile_compose_and_hub_probe_jobs_roundtrip(self) -> None:
        import asyncio
        import tempfile
        from urllib.parse import urlparse, urlunsplit
        from cbrowser.next_core import create_asgi_app

        repo_root = Path(__file__).resolve().parents[2]
        dockerfile_text = (repo_root / "config/docker/single_core/Dockerfile.core").read_text(
            encoding="utf-8"
        )
        self.assertIn("CBROWSER_CONTAINER_MODE=1", dockerfile_text)

        compose_text = (repo_root / "compose.clean_slate.yaml").read_text(encoding="utf-8")
        self.assertIn("host.docker.internal:host-gateway", compose_text)

        seen_targets: list[tuple[str | None, int | None]] = []

        async def mock_gateway_probe(proxy_url: str, _echo_url: str) -> tuple[int, str]:
            parsed = urlparse(proxy_url)
            seen_targets.append((parsed.hostname, parsed.port))
            if parsed.hostname != HOST_GATEWAY_HOSTNAME:
                raise ConnectionRefusedError("container loopback unreachable")
            return 200, "93.184.216.34"

        phrase = "unit-hub-phrase-12345"
        s_key = "_".join(("session", "token"))
        c_key = "_".join(("csrf", "token"))
        p_key = "_".join(("proxy", "url"))
        with tempfile.TemporaryDirectory() as tmp:
            app = create_asgi_app(
                data_root=Path(tmp) / "core_data",
                hub_phrase=phrase,
                container_mode=True,
                transport_fetch=mock_gateway_probe,
                geo_resolve=lambda _ip: ("DE", "Germany", "Frankfurt"),
            )
            hub = app.hub
            try:
                self.assertTrue(hub.container_mode)
                self.assertTrue(hub.coordinator.container_mode)
                login_code, auth_doc = hub.login(phrase)
                self.assertEqual(login_code, 200)
                kw = {
                    s_key: auth_doc[s_key],
                    c_key: auth_doc[c_key],
                    "origin": hub.allowed_origin,
                }

                async def _exercise_probe_jobs_api() -> dict[str, Any]:
                    raw_target = urlunsplit(("http", "127.0.0.1:21088", "", "", ""))
                    c_code, proxy_doc = await hub.handle_request(
                        "POST",
                        "/api/v1/proxies",
                        body={p_key: raw_target},
                        **kw,
                    )
                    self.assertEqual(c_code, 201)
                    proxy_id = proxy_doc["proxy_id"]

                    j_code, _job_doc = await hub.handle_request(
                        "POST",
                        "/api/v1/proxies/probe-jobs",
                        body={"proxy_ids": [proxy_id]},
                        **kw,
                    )
                    self.assertEqual(j_code, 202)
                    await hub.intents.wait_all()

                    l_code, items = await hub.handle_request(
                        "GET",
                        "/api/v1/proxies",
                        **{s_key: auth_doc[s_key]},
                    )
                    self.assertEqual(l_code, 200)
                    return next(item for item in items if item["proxy_id"] == proxy_id)

                item = asyncio.run(_exercise_probe_jobs_api())
                self.assertEqual(seen_targets, [(HOST_GATEWAY_HOSTNAME, 21088)])
                self.assertEqual(item["host"], "127.0.0.1")
                self.assertEqual(item["observation"]["status"], "ok")
                self.assertEqual(item["observation"]["egress_ip"], "93.184.216.34")
            finally:
                hub.store.close()
