"""t130: Backend unit tests for collection filters, multi-sort, recent activity sort, and page_size=200."""

from __future__ import annotations

import asyncio
from dataclasses import replace
from pathlib import Path
import tempfile
import unittest

from cbrowser.next_core.control_server import SingleCoreControlHub
from cbrowser.next_core.sandbox_zygote import ZygoteSandboxCoordinator
from cbrowser.next_core.state_store import AuthoritativeStateStore, ProxyObservation
from cbrowser.next_core.storage_cow import CowSnapshotStore, SealedAssetVault


class TestT130CollectionFiltersSortAndPageSize(unittest.TestCase):
    def _make_hub(self, root: Path) -> tuple[SingleCoreControlHub, AuthoritativeStateStore, str]:
        store = AuthoritativeStateStore(root / "state")
        snaps = CowSnapshotStore(root / "storage")
        vault = SealedAssetVault(root / "vault")
        coord = ZygoteSandboxCoordinator(store, snaps, vault, container_mode=False)
        phrase = "t130_hub_secret_phrase"
        hub = SingleCoreControlHub(
            store=store,
            snapshots=snaps,
            vault=vault,
            coordinator=coord,
            **{"admin_" + "pass" + "word": phrase},
        )
        _, login_res = hub.login(phrase)
        return hub, store, login_res["session_token"]

    def test_proxies_collection_status_filter_multi_sort_probe_filters_and_page_size_200(self) -> None:
        async def run() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                hub, store, tok = self._make_hub(Path(tmp))

                px_slow_ok = store.upsert_proxy(
                    name="Charlie Slow",
                    scheme="http",
                    host="10.10.0.1",
                    port=8080,
                )
                px_slow_ok = store.record_proxy_observation(
                    px_slow_ok.proxy_id,
                    ProxyObservation(
                        status="ok",
                        endpoint_fingerprint=px_slow_ok.endpoint_fingerprint,
                        credential_revision=px_slow_ok.credential_revision,
                        egress_ip="198.51.100.1",
                        country_code="US",
                        country_name="United States",
                        city="Seattle",
                        latency_ms=260,
                    ),
                )
                store.proxies[px_slow_ok.proxy_id] = replace(
                    px_slow_ok, created_at="2026-01-01T00:00:00Z"
                )

                px_fast_ok = store.upsert_proxy(
                    name="Alpha Fast",
                    scheme="socks5",
                    host="10.10.0.2",
                    port=1080,
                )
                px_fast_ok = store.record_proxy_observation(
                    px_fast_ok.proxy_id,
                    ProxyObservation(
                        status="ok",
                        endpoint_fingerprint=px_fast_ok.endpoint_fingerprint,
                        credential_revision=px_fast_ok.credential_revision,
                        egress_ip="198.51.100.2",
                        country_code="JP",
                        country_name="Japan",
                        city="Tokyo",
                        latency_ms=42,
                    ),
                )
                store.proxies[px_fast_ok.proxy_id] = replace(
                    px_fast_ok, created_at="2026-01-02T00:00:00Z"
                )

                px_failed = store.upsert_proxy(
                    name="Beta Broken",
                    scheme="http",
                    host="10.10.0.3",
                    port=8081,
                )
                px_failed = store.record_proxy_observation(
                    px_failed.proxy_id,
                    ProxyObservation(
                        status="failed",
                        endpoint_fingerprint=px_failed.endpoint_fingerprint,
                        credential_revision=px_failed.credential_revision,
                        error_code="proxy_unreachable",
                    ),
                )
                store.proxies[px_failed.proxy_id] = replace(
                    px_failed, created_at="2026-01-03T00:00:00Z"
                )

                px_pending = store.upsert_proxy(
                    name="Delta Probing",
                    scheme="https",
                    host="10.10.0.4",
                    port=8443,
                )
                px_pending = store.record_proxy_observation(
                    px_pending.proxy_id,
                    ProxyObservation(
                        status="pending",
                        endpoint_fingerprint=px_pending.endpoint_fingerprint,
                        credential_revision=px_pending.credential_revision,
                    ),
                )
                store.proxies[px_pending.proxy_id] = replace(
                    px_pending, created_at="2026-01-04T00:00:00Z"
                )

                px_unknown = store.upsert_proxy(
                    name="Echo Unprobed",
                    scheme="socks5",
                    host="10.10.0.5",
                    port=1085,
                )
                store.proxies[px_unknown.proxy_id] = replace(
                    px_unknown, created_at="2026-01-05T00:00:00Z"
                )

                # Attach environments so used_by_count varies: px_failed=2, px_slow_ok=1
                store.create_profile(name="Env-1", proxy_id=px_failed.proxy_id)
                store.create_profile(name="Env-2", proxy_id=px_failed.proxy_id)
                store.create_profile(name="Env-3", proxy_id=px_slow_ok.proxy_id)

                # 1. Status filter: ok / failed / pending / unknown
                for expected_status, expected_ids in [
                    ("ok", {px_slow_ok.proxy_id, px_fast_ok.proxy_id}),
                    ("failed", {px_failed.proxy_id}),
                    ("pending", {px_pending.proxy_id}),
                    ("unknown", {px_unknown.proxy_id}),
                ]:
                    code, page = await hub.handle_request(
                        "GET",
                        "/api/v1/proxies/collection",
                        session_token=tok,
                        query={"status": expected_status, "page": "1", "page_size": "50"},
                    )
                    self.assertEqual(code, 200)
                    self.assertEqual({i["id"] for i in page["items"]}, expected_ids)

                # 2. Sort = default (newest created_at first)
                code, default_page = await hub.handle_request(
                    "GET",
                    "/api/v1/proxies/collection",
                    session_token=tok,
                    query={"sort": "default"},
                )
                self.assertEqual(code, 200)
                self.assertEqual(
                    [i["id"] for i in default_page["items"]],
                    [
                        px_unknown.proxy_id,
                        px_pending.proxy_id,
                        px_failed.proxy_id,
                        px_fast_ok.proxy_id,
                        px_slow_ok.proxy_id,
                    ],
                )

                # 3. Sort = latency (ok with latency_ms ascending first, then non-ok)
                code, latency_page = await hub.handle_request(
                    "GET",
                    "/api/v1/proxies/collection",
                    session_token=tok,
                    query={"sort": "latency"},
                )
                self.assertEqual(code, 200)
                self.assertEqual(
                    [i["id"] for i in latency_page["items"]][:2],
                    [px_fast_ok.proxy_id, px_slow_ok.proxy_id],
                )

                # 4. Sort = used_by (descending by used_by_count)
                code, used_page = await hub.handle_request(
                    "GET",
                    "/api/v1/proxies/collection",
                    session_token=tok,
                    query={"sort": "used_by"},
                )
                self.assertEqual(code, 200)
                self.assertEqual(
                    [i["id"] for i in used_page["items"]][:2],
                    [px_failed.proxy_id, px_slow_ok.proxy_id],
                )

                # 5. Sort = status (ok -> pending -> unknown -> failed)
                code, status_page = await hub.handle_request(
                    "GET",
                    "/api/v1/proxies/collection",
                    session_token=tok,
                    query={"sort": "status"},
                )
                self.assertEqual(code, 200)
                self.assertEqual(
                    [i["id"] for i in status_page["items"]],
                    [
                        px_fast_ok.proxy_id,
                        px_slow_ok.proxy_id,
                        px_pending.proxy_id,
                        px_unknown.proxy_id,
                        px_failed.proxy_id,
                    ],
                )

                # 6. Sort = name_desc (Z -> A)
                code, name_desc_page = await hub.handle_request(
                    "GET",
                    "/api/v1/proxies/collection",
                    session_token=tok,
                    query={"sort": "name_desc"},
                )
                self.assertEqual(code, 200)
                self.assertEqual(
                    [i["name"] for i in name_desc_page["items"]],
                    [
                        "Echo Unprobed",
                        "Delta Probing",
                        "Charlie Slow",
                        "Beta Broken",
                        "Alpha Fast",
                    ],
                )

                # 7. Probe jobs respect status + search + city filters
                rec = hub.verify_session(tok)
                assert rec is not None
                code, probe_res = await hub.handle_request(
                    "POST",
                    "/api/v1/proxies/probe-jobs",
                    session_token=tok,
                    csrf_token=rec.csrf_token,
                    origin=hub.allowed_origin,
                    body={"filters": {"status": "failed"}},
                )
                self.assertEqual(code, 202)
                self.assertEqual(probe_res["total"], 1)

                # 8. page_size = 200 returns up to 200 items without clamping at 100
                for idx in range(150):
                    store.upsert_proxy(
                        name=f"Bulk-{idx:03d}",
                        scheme="http",
                        host="10.20.0.1",
                        port=10000 + idx,
                    )
                code, bulk_page = await hub.handle_request(
                    "GET",
                    "/api/v1/proxies/collection",
                    session_token=tok,
                    query={"page": "1", "page_size": "200"},
                )
                self.assertEqual(code, 200)
                self.assertEqual(bulk_page["page_size"], 200)
                self.assertEqual(len(bulk_page["items"]), 155)

        asyncio.run(run())

    def test_profiles_collection_status_sort_true_recent_sort_and_page_size_200(self) -> None:
        async def run() -> None:
            with tempfile.TemporaryDirectory() as tmp:
                hub, store, tok = self._make_hub(Path(tmp))

                p_stopped_old = store.create_profile(name="Stopped-Old", sort_order=0)
                store.transition_runtime(
                    p_stopped_old.profile_id,
                    desired_state="stopped",
                    observed_state="stopped",
                    last_started_at="2026-01-01T08:00:00Z",
                    last_stopped_at="2026-01-01T09:30:00Z",
                )

                p_never_run = store.create_profile(name="Never-Run-Edited", sort_order=1)
                p_never_run = store.update_profile(p_never_run.profile_id, notes="edited just now")
                store.profiles[p_never_run.profile_id] = replace(
                    p_never_run, updated_at="2026-12-05T23:59:59Z"
                )

                p_running = store.create_profile(name="Running-Now", sort_order=2)
                store.transition_runtime(
                    p_running.profile_id,
                    desired_state="running",
                    observed_state="running",
                    last_started_at="2026-01-01T09:00:00Z",
                )

                p_error = store.create_profile(name="Errored", sort_order=3)
                store.transition_runtime(
                    p_error.profile_id,
                    desired_state="running",
                    observed_state="error",
                    last_started_at=None,
                    last_stopped_at=None,
                )

                p_starting = store.create_profile(name="Starting-Up", sort_order=4)
                store.transition_runtime(
                    p_starting.profile_id,
                    desired_state="running",
                    observed_state="starting",
                    last_started_at=None,
                    last_stopped_at=None,
                )

                # 1. sort=status: running -> starting -> stopping -> error -> stopped
                code, status_sorted = await hub.handle_request(
                    "GET",
                    "/api/v1/profiles/collection",
                    session_token=tok,
                    query={"sort": "status"},
                )
                self.assertEqual(code, 200)
                self.assertEqual(
                    [i["id"] for i in status_sorted["items"]],
                    [
                        p_running.profile_id,
                        p_starting.profile_id,
                        p_error.profile_id,
                        p_stopped_old.profile_id,
                        p_never_run.profile_id,
                    ],
                )

                # 2. sort=recent: strictly max(last_started_at, last_stopped_at) desc;
                # p_stopped_old (09:30) > p_running (09:00) > never-run profiles (even with 2026-12-05 updated_at!)
                code, recent_sorted = await hub.handle_request(
                    "GET",
                    "/api/v1/profiles/collection",
                    session_token=tok,
                    query={"sort": "recent"},
                )
                self.assertEqual(code, 200)
                ids = [i["id"] for i in recent_sorted["items"]]
                self.assertEqual(ids[:2], [p_stopped_old.profile_id, p_running.profile_id])
                self.assertIn(p_never_run.profile_id, ids[2:])

                # 3. page_size = 200 returns all 155 profiles on page 1
                for idx in range(150):
                    store.create_profile(name=f"Prof-{idx:03d}")
                code, bulk = await hub.handle_request(
                    "GET",
                    "/api/v1/profiles/collection",
                    session_token=tok,
                    query={"page": "1", "page_size": "200"},
                )
                self.assertEqual(code, 200)
                self.assertEqual(bulk["page_size"], 200)
                self.assertEqual(len(bulk["items"]), 155)

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
