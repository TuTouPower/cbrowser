"""t0365: next_core sandbox containers join the core compose project grouping.

Sandboxes must carry ``com.docker.compose.project`` (same value as the core
container's project, sourced from ``CBROWSER_COMPOSE_PROJECT``) and
``com.docker.compose.service=<NNNN>-sandbox`` on both creation paths
(Engine API payload and host ``docker run`` CLI), so OrbStack/Docker Desktop
group them with ``cbrowser-core`` instead of the ungrouped root list.
"""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from cbrowser.next_core import (
    AuthoritativeStateStore,
    CowSnapshotStore,
    DockerSandboxBackend,
    SealedAssetVault,
    ZygoteSandboxCoordinator,
)
from cbrowser.next_core.cli import _build_serve_backend


class SandboxComposeGroupingTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.store = AuthoritativeStateStore(self.root / "state")
        self.snapshots = CowSnapshotStore(self.root / "cow", min_free_headroom_bytes=1024)
        self.vault = SealedAssetVault(self.root / "vault")
        fdir = self.root / "fonts"
        fdir.mkdir()
        (fdir / "Arial.ttf").write_bytes(b"TTF_PAYLOAD" * 64)
        self.font_rec = self.vault.import_and_seal_directory(
            asset_kind="font_set",
            source_dir=fdir,
            platform="windows",
        )
        self.prof = self.store.create_profile(name="Grouping", font_set_id=self.font_rec.asset_id)
        coord = ZygoteSandboxCoordinator(self.store, self.snapshots, self.vault)
        self.spec = asyncio.run(coord.start_profile(self.prof.profile_id))

    def tearDown(self) -> None:
        self.store.close()
        self._tmp.cleanup()

    def _engine_backend(self, **kwargs: object) -> DockerSandboxBackend:
        return DockerSandboxBackend(
            zygote_image="cbrowser-zygote:test",
            storage_volume="vol_storage",
            vault_volume="vol_vault",
            runtime_volume="vol_runtime",
            **kwargs,  # type: ignore[arg-type]
        )

    def test_cli_args_carry_compose_grouping_labels(self) -> None:
        backend = DockerSandboxBackend(zygote_image="cbrowser-zygote:test", compose_project="myproj")
        args = backend.build_docker_run_args(
            self.prof,
            self.spec,
            container_name="cbrowser-sandbox-0001-test",
            spec_dir=self.root / "spec",
            sock_dir=self.root / "sock",
        )
        self.assertIn("com.docker.compose.project=myproj", args)
        self.assertIn(
            f"com.docker.compose.service={self.prof.display_number:04d}-sandbox",
            args,
        )

    def test_engine_payload_carries_compose_grouping_labels(self) -> None:
        backend = self._engine_backend(compose_project="myproj")
        payload = backend._build_engine_container_payload(self.prof, self.spec)
        self.assertEqual(
            payload["Labels"],
            {
                "com.docker.compose.project": "myproj",
                "com.docker.compose.service": f"{self.prof.display_number:04d}-sandbox",
            },
        )

    def test_default_compose_project_is_cbrowser(self) -> None:
        backend = self._engine_backend()
        payload = backend._build_engine_container_payload(self.prof, self.spec)
        self.assertEqual(payload["Labels"]["com.docker.compose.project"], "cbrowser")

    def test_serve_backend_wiring_passes_compose_project(self) -> None:
        args = SimpleNamespace(
            docker_backend=True,
            macos_backend=False,
            zygote_image="cbrowser-zygote:test",
            runtime_sock_root=self.root / "run",
            storage_volume=None,
            vault_volume=None,
            runtime_volume=None,
            artifacts_volume=None,
            data_root=self.root,
            engine_cache_volume=None,
            engine_cache_dir=None,
            compose_project="envproj",
        )
        backend, _ = _build_serve_backend(args)  # type: ignore[arg-type]
        assert isinstance(backend, DockerSandboxBackend)
        self.assertEqual(backend.compose_project, "envproj")

    def test_core_compose_passes_project_env_into_core_container(self) -> None:
        repo_root = Path(__file__).resolve().parents[2]
        compose = (repo_root / "compose.core.yaml").read_text(encoding="utf-8")
        self.assertIn(
            'CBROWSER_COMPOSE_PROJECT: "${CBROWSER_COMPOSE_PROJECT:-cbrowser}"',
            compose,
        )


if __name__ == "__main__":
    unittest.main()
