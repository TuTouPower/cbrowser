# cbrowser

English | [简体中文](README_cn.md)

cbrowser is a self-hosted, single-machine Docker system for privacy browsing and multi-identity isolation. It pairs a single core control hub (`next_core`) with pre-warmed container sandboxes (`cbrowser-zygote`). Google Chrome is the only officially supported external client: remote video and audio travel over the same-origin binary `CBSF/CBAU` WebSocket stream and render through native Canvas with low latency, and every environment gets its own container network, font whitelist, and storage isolation.

## 1. Architecture

- **`cbrowser-core` (single core control hub)**: a single-process ASGI service that serves the frontend static assets, the `/api/v1/*` control API, incremental SSE at `/api/v1/events`, the binary `CBSF/CBAU` surface stream at `/stream/{profileId}/surface`, and the fenced automation endpoint `/api/v1/automation/profiles/{profileId}/cdp`. State lives in an in-memory authoritative state graph persisted to an append-only CRC32 write-ahead log (WAL).
- **`cbrowser-zygote` (isolated browser sandbox)**: each running environment boots its own non-root container with a read-only root filesystem, bundling the CloakBrowser privacy fingerprint engine, Xvfb/Openbox, PulseAudio, the `guest_daemon` dirty-rectangle capture pipeline, and a table-level `nftables` (`inet cbrowser_egress`) dual-stack egress firewall.
- **Detailed design and contracts**: full topology and module boundaries in [System architecture](docs/blueprint/architecture.md); domain glossary in [Domain model](docs/blueprint/domain.md).

## 2. Core UI features

- **Minimal navigation shell**: the left rail permanently exposes Environments / Proxies / Files (`/files`) / Workspace plus a Settings dialog docked at the bottom (light and dark modes, Chinese and English, idle auto-sleep, platform font packs, and a managed extension library), with 200–360px drag resizing and a 72px icon-rail collapse.
- **Profile management and identity alignment**: filter by state, group, platform (Windows / macOS), and proxy, with multi-dimensional sorting (default, running state, last active, name ascending/descending, creation time) and a persistent pager for 20 / 50 / 100 / 200 rows. The effective timezone resolves automatically (manual → proxy region → host timezone), while the proxy dropdown shows live latency and failure reasons.
- **Proxy library with concurrent probing**: import proxies from four link formats in one step, filter by protocol, country, city, and status, and sort across dimensions while a server-side async job concurrently probes real egress IP, geolocation, and millisecond latency.
- **Unified 1–6 window workbench**: single-window (`/session/:profileId`) and split view (`/session?view=split`) share one native `NativeSurfaceCanvas` stage, supporting drag-to-swap panes, a draggable splitter, gated paste, and a full-screen focus mode with zero remounts.

## 3. Quick start

Prerequisites: a running Linux Docker Engine (OrbStack recommended on macOS), Docker Compose v2, and Node.js 26 LTS. Prepare the owner-only (`0600`) admin password file as described in the [deployment guide](DOCKER_DEPLOYMENT.md), then build and start from the repository root:

```bash
npm --prefix src/frontend run build
docker volume create cbrowser-data
docker build -f config/docker/single_core/Dockerfile.core -t cbrowser-core:2.0.0 .
docker build -f config/docker/single_core/Dockerfile.zygote -t cbrowser-zygote:2.0.0 .
docker compose -f compose.core.yaml up -d
```

Once `cbrowser-core` reports `Up` in `docker compose -f compose.core.yaml ps` and `GET /api/v1/health` returns `"status": "ok"`, open the default local port `56661` (plain HTTP on loopback) in Google Chrome on the same machine and sign in.

## 4. Operations and development

- **Deployment and operations**: volume layout, environment variables, optional TLS / reverse proxy, multi-instance isolation, copy-on-write restore points, and troubleshooting are covered in the [containerized deployment and operations manual](DOCKER_DEPLOYMENT.md) and the [single-core delivery and acceptance handover guide](docs/guides/clean_slate_verification_handover.md).
- **Development and gates**: code and documentation conventions live in [Project conventions](docs/blueprint/conventions.md); the full quality gate entry point is `scripts/run_gates.sh` (contract defined in [Testing gates](docs/blueprint/testing.md)); task records are kept under `docs/tasks/`.
