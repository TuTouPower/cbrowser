"""t117 AC-004: zero-viewer media topology repair and on-demand first frame."""

from __future__ import annotations

import asyncio
import statistics
import time
from pathlib import Path

import pytest
from docker.errors import APIError, NotFound
from frontend_app_probe.harness import FrontendAppTopologyHarness
from test_frontend_app_e2e import launch_browser, open_session, ui_login, wait_iframe_stats
from test_t113_lifecycle_e2e import _T113LifecycleHarness, _inspect_browser_runtime_proc
from wait import poll_until

pytestmark = [
    pytest.mark.serial,
    pytest.mark.e2e_images(
        "CBROWSER_API_TEST_IMAGE",
        "CBROWSER_CADDY_TEST_IMAGE",
        "CBROWSER_GATEWAY_IMAGE",
        "CBROWSER_RUNTIME_TEST_IMAGE",
        "CBROWSER_STREAM_TEST_IMAGE",
        "CBROWSER_SUPERVISOR_TEST_IMAGE",
    ),
]


def _media_network_name(harness: FrontendAppTopologyHarness, profile_id: str) -> str:
    return f"{harness.prefix}-net-{profile_id}"


def _network_endpoint_ids(harness: FrontendAppTopologyHarness, name: str) -> set[str]:
    try:
        network = harness.docker_client.networks.get(name)
        network.reload()
    except NotFound:
        return set()
    return set((network.attrs.get("Containers") or {}).keys())


def _network_attrs(harness: FrontendAppTopologyHarness, name: str) -> dict | None:
    try:
        return harness.docker_client.networks.get(name).attrs
    except NotFound:
        return None


def _container_id(harness: FrontendAppTopologyHarness, name: str) -> str:
    return harness.docker_client.containers.get(name).id


def _assert_media_plan(
    harness: FrontendAppTopologyHarness,
    name: str,
    expected: dict,
    gateway_id: str,
) -> None:
    attrs = _network_attrs(harness, name)
    assert attrs is not None, f"media network missing: {name}"
    labels = attrs.get("Labels") or {}
    assert labels.get("com.cbrowser.media-subnet") == expected["subnet"]
    assert labels.get("com.cbrowser.media-ip-range") == expected["ip_range"]
    assert labels.get("com.cbrowser.gateway-endpoint") == expected["gateway_endpoint"]
    ipam = (attrs.get("IPAM") or {}).get("Config") or []
    assert any(
        entry.get("Subnet") == expected["subnet"]
        and entry.get("IPRange") == expected["ip_range"]
        for entry in ipam
    ), ipam
    endpoints = attrs.get("Containers") or {}
    gateway_endpoint = (endpoints.get(gateway_id) or {}).get("IPv4Address", "")
    assert gateway_endpoint.split("/")[0] == expected["gateway_endpoint"]


@pytest.mark.asyncio
async def test_t117_zero_viewer_media_network_loss_and_gateway_reattach(
    tmp_path: Path,
) -> None:
    harness = FrontendAppTopologyHarness(tmp_path, stream_idle_grace_sec=2.0)
    await harness.start()
    pw, browser, context = await launch_browser()
    try:
        page = await context.new_page()
        await ui_login(page, harness)
        async with await harness.api_client() as client:
            created = await client.post(
                "/api/v1/profiles",
                json={"name": "t117 topology recovery", "geoip": False},
            )
            created.raise_for_status()
            profile_id = created.json()["id"]
            await harness.set_desired_state(profile_id, "running")
        await harness.wait_runtime(profile_id, desired="running", observed="running")
        await page.close()
        assert harness.container_presence(profile_id) == {
            "browser": True,
            "stream": False,
        }

        browser_name = harness.browser_container_name(profile_id)
        assert browser_name is not None
        browser_before = await asyncio.to_thread(
            _inspect_browser_runtime_proc, browser_name
        )
        browser_pid = browser_before["health"]["details"]["browser_pid"]
        browser_id = _container_id(harness, browser_name)
        gateway_name = f"{harness.prefix}-gateway"
        gateway_id = _container_id(harness, gateway_name)
        net_name = _media_network_name(harness, profile_id)
        healthy_samples: list[float] = []
        recovery_samples: list[float] = []
        last_stream_attrs: dict = {}

        async def sample_viewer(
            label: str, bucket: list[float], *, wait_stop: bool = True
        ) -> None:
            nonlocal last_stream_attrs
            page = await context.new_page()
            started = time.monotonic()
            try:
                await open_session(page, harness, profile_id)
                stats = await wait_iframe_stats(
                    page, name=f"t117 {label}", timeout=60.0
                )
                assert stats["video"]["framesDecoded"] > 0
                elapsed = time.monotonic() - started
                assert elapsed <= 20.0, (label, elapsed)
                stream_rows = [
                    row
                    for row in harness.docker_client.api.containers(
                        all=True,
                        filters={"label": f"com.cbrowser.profile-id={profile_id}"},
                    )
                    if (row.get("Labels") or {}).get("com.cbrowser.role")
                    == "stream"
                ]
                assert len(stream_rows) == 1, (label, len(stream_rows))
                last_stream_attrs = harness.docker_client.api.inspect_container(
                    stream_rows[0]["Id"]
                )
                bucket.append(elapsed)
            finally:
                await page.close()
            if not wait_stop:
                return
            await poll_until(
                lambda: asyncio.to_thread(harness.container_presence, profile_id),
                lambda presence: presence.get("stream") is False,
                timeout=15.0,
                interval=0.25,
                description=f"Stream stops after {label} Viewer closes",
            )

        # Fault 1: Gateway detached while the Browser stays running and no
        # Stream/Viewer exists. The scan must re-attach it at the fixed
        # endpoint without creating a Stream.
        network = harness.docker_client.networks.get(net_name)
        network_before = {
            "ipam": (network.attrs.get("IPAM") or {}).get("Config"),
            "gateway_endpoint": (network.attrs.get("Labels") or {}).get(
                "com.cbrowser.gateway-endpoint"
            ),
            "subnet": (network.attrs.get("Labels") or {}).get(
                "com.cbrowser.media-subnet"
            ),
            "ip_range": (network.attrs.get("Labels") or {}).get(
                "com.cbrowser.media-ip-range"
            ),
        }
        for index in range(3):
            await sample_viewer(
                f"healthy-{index + 1}", healthy_samples, wait_stop=False
            )
        await poll_until(
            lambda: asyncio.to_thread(harness.container_presence, profile_id),
            lambda presence: presence.get("stream") is False,
            timeout=15.0,
            interval=0.25,
            description="Stream stops after healthy samples",
        )
        assert statistics.median(healthy_samples) <= 5.0, healthy_samples

        gateway_c = harness.docker_client.containers.get(gateway_id)
        network.disconnect(gateway_c)
        assert gateway_id not in _network_endpoint_ids(harness, net_name)
        await poll_until(
            lambda: asyncio.to_thread(_network_endpoint_ids, harness, net_name),
            lambda ids: gateway_id in ids,
            timeout=30.0,
            interval=0.5,
            description="Gateway re-attached by zero-viewer convergence",
        )
        assert harness.container_presence(profile_id) == {
            "browser": True,
            "stream": False,
        }
        _assert_media_plan(harness, net_name, network_before, gateway_id)
        await sample_viewer("fault-1", recovery_samples)

        # Fault 2: remove the whole media network. The Browser is detached
        # first; the Supervisor must rebuild the network, reconnect the same
        # Browser, and keep zero Stream until a Viewer arrives.
        network = harness.docker_client.networks.get(net_name)
        for cid in list((network.attrs.get("Containers") or {}).keys()):
            network.disconnect(harness.docker_client.containers.get(cid))
        network.remove()
        with pytest.raises(Exception):
            harness.docker_client.networks.get(net_name)

        await poll_until(
            lambda: asyncio.to_thread(
                lambda: harness.docker_client.networks.list(names=[net_name])
            ),
            lambda items: bool(items),
            timeout=45.0,
            interval=0.5,
            description="media network rebuilt with zero viewers",
        )
        try:
            await poll_until(
                lambda: asyncio.to_thread(_network_endpoint_ids, harness, net_name),
                lambda ids: browser_id in ids and gateway_id in ids,
                timeout=90.0,
                interval=0.5,
                description="Browser and Gateway re-attached after media rebuild",
            )
        except TimeoutError:
            endpoint_ids = await asyncio.to_thread(
                _network_endpoint_ids, harness, net_name
            )
            names = {}
            for cid in endpoint_ids:
                try:
                    names[cid] = harness.docker_client.containers.get(cid).name
                except Exception:
                    names[cid] = "missing"
            raise AssertionError(
                f"media endpoints missing browser={browser_id} gateway={gateway_id}: {names}"
            ) from None
        assert harness.container_presence(profile_id) == {
            "browser": True,
            "stream": False,
        }
        browser_after_repair = await asyncio.to_thread(
            _inspect_browser_runtime_proc, browser_name
        )
        assert browser_after_repair["health"]["details"]["browser_pid"] == browser_pid
        assert _container_id(harness, browser_name) == browser_id
        _assert_media_plan(harness, net_name, network_before, gateway_id)
        await sample_viewer("fault-2", recovery_samples)

        # Fault 3: recreate the network with the recorded ownership and
        # media-spec labels but a nonconforming live IPAM config. The
        # Supervisor must treat this as configuration drift and rebuild the
        # media network around the same Browser, still with zero Stream.
        network = harness.docker_client.networks.get(net_name)
        network.reload()
        drift_labels = dict(network.attrs.get("Labels") or {})
        for cid in list((network.attrs.get("Containers") or {}).keys()):
            network.disconnect(harness.docker_client.containers.get(cid))
        network.remove()
        drifted = None
        for _ in range(5):
            try:
                drifted = await asyncio.to_thread(
                    harness.docker_client.networks.create,
                    net_name,
                    driver="bridge",
                    labels=drift_labels,
                )
                break
            except APIError:
                existing = await asyncio.to_thread(_network_attrs, harness, net_name)
                if existing is None:
                    await asyncio.sleep(0.1)
                    continue
                current = harness.docker_client.networks.get(net_name)
                for cid in list((current.attrs.get("Containers") or {}).keys()):
                    current.disconnect(harness.docker_client.containers.get(cid))
                current.remove()
                await asyncio.sleep(0.1)
        assert drifted is not None
        drifted.reload()
        live_ipam = ((drifted.attrs.get("IPAM") or {}).get("Config") or [{}])[0]
        assert live_ipam.get("Subnet") != drift_labels.get("com.cbrowser.media-subnet")
        await poll_until(
            lambda: asyncio.to_thread(_network_attrs, harness, net_name),
            lambda attrs: attrs is not None
            and (attrs.get("Labels") or {}).get("com.cbrowser.media-spec")
            and (attrs.get("Options") or {}).get("com.docker.network.bridge.name"),
            timeout=90.0,
            interval=0.5,
            description="drifted media network rebuilt to the recorded plan",
        )
        await poll_until(
            lambda: asyncio.to_thread(_network_endpoint_ids, harness, net_name),
            lambda ids: browser_id in ids and gateway_id in ids,
            timeout=90.0,
            interval=0.5,
            description="Browser and Gateway re-attached after drift repair",
        )
        assert harness.container_presence(profile_id) == {"browser": True, "stream": False}
        assert _container_id(harness, browser_name) == browser_id
        _assert_media_plan(harness, net_name, network_before, gateway_id)
        await sample_viewer("fault-3", recovery_samples)
        assert all(sample <= 20.0 for sample in recovery_samples), recovery_samples
        assert last_stream_attrs["HostConfig"]["IpcMode"] in (
            f"container:{browser_name}",
            f"container:{browser_id}",
        )
        mount_destinations = {
            m.get("Destination") for m in last_stream_attrs.get("Mounts") or []
        }
        assert "/tmp/.X11-unix/X99" in mount_destinations
        assert "/pulse" in mount_destinations
        assert "/tmp/.Xauthority" in mount_destinations
        browser_final = await asyncio.to_thread(
            _inspect_browser_runtime_proc, browser_name
        )
        assert browser_final["health"]["details"]["browser_pid"] == browser_pid
        await poll_until(
            lambda: asyncio.to_thread(harness.container_presence, profile_id),
            lambda presence: presence.get("stream") is False,
            timeout=15.0,
            interval=0.25,
            description="Stream stops after the final Viewer closes",
        )
    finally:
        await context.close()
        await browser.close()
        await pw.stop()
        await harness.cleanup()


@pytest.mark.asyncio
async def test_t117_idle_wake_first_frame_three_samples(tmp_path: Path) -> None:
    """t117 AC-004: three idle_sleep -> Viewer wake cycles stay within 20s median (p189)."""
    harness = _T113LifecycleHarness(tmp_path / "wake", stream_idle_grace_sec=1.0)
    await harness.start()
    pw, browser, context = await launch_browser()
    try:
        page = await context.new_page()
        await ui_login(page, harness)
        async with await harness.api_client() as client:
            settings_resp = await client.patch(
                "/api/v1/settings",
                json={"idle_sleep_enabled": True, "idle_sleep_minutes": 1},
            )
            settings_resp.raise_for_status()
            created = await client.post(
                "/api/v1/profiles",
                json={"name": "t117 wake samples", "geoip": False},
            )
            created.raise_for_status()
            profile_id = created.json()["id"]
            await harness.set_desired_state(profile_id, "running")
        await harness.wait_runtime(profile_id, desired="running", observed="running")
        await page.close()
        samples: list[float] = []
        for index in range(3):
            await poll_until(
                lambda: asyncio.to_thread(
                    harness.runtime_containers_gone, profile_id
                ),
                bool,
                timeout=90.0,
                interval=0.5,
                description=f"instance sleeps before wake sample {index + 1}",
            )
            viewer = await context.new_page()
            started = time.monotonic()
            try:
                await open_session(viewer, harness, profile_id)
                stats = await wait_iframe_stats(
                    viewer, name=f"t117 wake {index + 1}", timeout=60.0
                )
            finally:
                await viewer.close()
            assert stats["video"]["framesDecoded"] > 0
            samples.append(time.monotonic() - started)
        assert statistics.median(samples) <= 20.0, samples
    finally:
        await context.close()
        await browser.close()
        await pw.stop()
        await harness.cleanup()
