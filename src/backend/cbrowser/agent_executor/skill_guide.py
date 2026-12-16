"""Self-contained CLI usage and JSON action-program guide for ``cbrowser-agent skill``."""

from __future__ import annotations

from cbrowser.next_core.state_store import DEFAULT_HTTPS_PORT

SKILL_GUIDE_TEXT = """# cbrowser-agent CLI & Privacy Browser Automation Guide

`cbrowser-agent` is the unified host CLI for operating BOTH:
1. **`cbrowser` Control Plane** — isolated privacy profiles, proxy exit-IPs, sandbox lifecycle, `cbat_` tokens and `/exchange` file transfers.
2. **CloakBrowser Privacy Sandbox** — anti-fingerprint browser tabs over the fenced `WS /api/v1/automation/profiles/{profileId}/cdp` tunnel without raw CDP port exposure or Playwright fingerprint leaks.

## 1. Endpoints & Credential Custody

- **Control Plane URL**: `CBROWSER_BASE_URL` (default `http://127.0.0.1:__DEFAULT_PORT__`).
- **Control Plane Auth** (used by `status`, `profiles`, `proxies`, `tokens`, `artifacts`):
  - Cached session: `~/.cache/cbrowser/admin_session.json` (`0600` atomic write, auto-refreshed).
  - Password sources (when login is required): `--password-file <path>`, `CBROWSER_ADMIN_PASSWORD_FILE`, `CBROWSER_PASSWORD`, or `./config/deploy/secrets/admin_password`.
- **Browser Automation Token** (used by `run`):
  - Mint once and save securely (`0600`, plaintext never printed to stdout):
    ```bash
    cbrowser-agent tokens issue --name agent --save-to ~/.config/cbrowser/agent_token
    ```
  - Loaded from `--token-file <path>`, `CBROWSER_AGENT_TOKEN`, or `~/.config/cbrowser/agent_token` (or `$CBROWSER_TOKEN_FILE`). Never pass tokens on command-line arguments.

## 2. Operating `cbrowser` Control Plane

`<profile>` accepts `profile_id` (`prf_...`), `#<display_number>` (e.g. `#1`), or unique profile `name`:

```bash
# Check service health, active profile count, and host resource snapshot
cbrowser-agent status

# Manage isolated privacy profiles
cbrowser-agent profiles list
cbrowser-agent profiles list --status running_exact
cbrowser-agent profiles get "#1"
cbrowser-agent profiles create --name "US-Account-01" --proxy prx_xxx --os windows --locale en-US
cbrowser-agent profiles update "US-Account-01" --proxy prx_yyy --timezone auto
cbrowser-agent profiles start "US-Account-01"
cbrowser-agent profiles restart "US-Account-01"
cbrowser-agent profiles stop "US-Account-01"

# Manage proxies and probe exit IP / GeoIP / latency
cbrowser-agent proxies list
cbrowser-agent proxies add --name "US-ISP-1" --url "socks5://user:pass@1.2.3.4:1080"
cbrowser-agent proxies probe --all

# Bridge files between host and read-only Docker sandbox (/exchange)
cbrowser-agent artifacts push "US-Account-01" ./avatar.png
# -> returns {"sandbox_path": "/exchange/uploads/avatar.png", ...} for set_input_files
cbrowser-agent artifacts list "US-Account-01"
cbrowser-agent artifacts pull "US-Account-01" report.pdf --out /tmp/report.pdf

# Read-only macOS Google Chrome profile discovery & ImportBundle export (loopback only)
cbrowser-agent chrome-import discover --json
# Export into one stopped existing profile (supports #N, prf_..., or unique name; --wait enabled by default)
cbrowser-agent chrome-import export --profile "Default" --env "US-Account-01" --confirm-keychain
# Or create a new profile with --import-token-file / admin session
cbrowser-agent chrome-import export --profile "Default" --target new --name "Chrome-Default" --direct-egress-confirmed --confirm-keychain
```

## 3. Operating the Privacy Browser (`cbrowser-agent run`)

`cbrowser-agent run --profile <profile>` automatically wakes a stopped/sleeping sandbox, resolves its live `runtime_instance_id` and fenced CDP WebSocket URL, executes a `"version": 1` JSON program from `stdin` (or `--program-file`), persists snapshot `ref`s + page ownership ledger in `~/.cache/cbrowser/agent-executor/<profile>_<runtime>.json`, and prints JSON results to `stdout`.

### End-to-End Workflow Example

```bash
# Step 1: Open a managed tab, wait for load, and capture DOM/AX snapshot refs (returned in result.nodes)
cbrowser-agent run --profile "US-Account-01" <<'EOF'
{
  "version": 1,
  "steps": [
    {"action": "new_page", "url": "https://example.com"},
    {"action": "wait_for", "expression": "document.readyState === 'complete'", "timeoutMs": 15000},
    {"action": "snapshot"}
  ]
}
EOF

# Step 2: Interact using live refs from result.nodes (active target persists across calls)
cbrowser-agent run --profile "US-Account-01" <<'EOF'
{
  "version": 1,
  "steps": [
    {"action": "input", "ref": "f0e1", "text": "search query"},
    {"action": "press_key", "key": "Enter"},
    {"action": "extract", "expression": "({title: document.title, url: location.href})"},
    {"action": "screenshot", "path": "/tmp/page.png"}
  ]
}
EOF

# Step 3: Close only pages created by this agent session (user tabs & last tab stay protected)
cbrowser-agent run --profile "US-Account-01" <<'EOF'
{"version": 1, "steps": [{"action": "cleanup"}]}
EOF
```

### Supported Action Steps (`program.version == 1`)

`targetId` may be passed explicitly on any page step, set to `"@active"`, or omitted after `new_page` / `adopt` in the same `(profile, runtime_instance)` session:

- `{"action": "targets"}` -> lists open tabs (`target_id`, `url`, `title`, `origin`, `manageable`, `cleanable`, `active`).
- `{"action": "new_page", "url": "https://..."}` -> opens an agent-owned (`cleanable: true`) tab and sets it active.
- `{"action": "adopt", "targetId": "<id>"}` -> grants management over an existing user tab (`cleanable` stays `false`) and sets it active.
- `{"action": "navigate", "targetId": "<opt>", "url": "https://..."}` -> navigates target tab.
- `{"action": "snapshot", "targetId": "<opt>"}` -> builds pierced DOM + AX snapshot (`{"target_id": ..., "nodes": [{"ref": "f0e0", ...}]}`).
- `{"action": "click", "targetId": "<opt>", "ref": "f0e0"}` -> validates ref liveness, scrolls into view, dispatches trusted CDP mouse click (returns early with `"dialog"` if click opens JS alert/confirm/prompt).
- `{"action": "input", "targetId": "<opt>", "ref": "f0e1", "text": "..."}` -> validates ref, focuses node, inserts text via CDP `Input.insertText`.
- `{"action": "press_key", "targetId": "<opt>", "key": "Enter", "ref": "<opt>"}` -> optionally focuses `ref`, dispatches trusted `keyDown`/`keyUp` (`Enter`, `Tab`, `Escape`, `Backspace`, `ArrowDown`, etc.).
- `{"action": "wait_for", "targetId": "<opt>", "expression": "<js>", "timeoutMs": 10000}` -> polls until JS expression returns truthy.
- `{"action": "extract", "targetId": "<opt>", "expression": "<js>"}` -> evaluates JS (`returnByValue`, `awaitPromise`) and returns `{"value": ...}`.
- `{"action": "screenshot", "targetId": "<opt>", "path": "/tmp/out.png", "fullPage": false}` -> saves tab PNG to host `path`.
- `{"action": "set_input_files", "targetId": "<opt>", "ref": "f0e3", "files": ["/exchange/uploads/doc.pdf"]}` -> binds sandbox file paths pushed via `cbrowser-agent artifacts push`.
- `{"action": "dialog_wait", "targetId": "<opt>", "timeoutMs": 10000}` / `{"action": "dialog_answer", "targetId": "<opt>", "answer": "accept"|"dismiss", "promptText": "<opt>"}` -> explicit JS modal handling.
- `{"action": "permission", "targetId": "<opt>", "kind": "camera|microphone|notifications|..."}` -> returns structured human-assistance payload (never spoofs native browser permission prompts).
- `{"action": "wait_for_target_count", "count": 2, "timeoutMs": 10000}` -> waits for popup/tab count.
- `{"action": "cleanup"}` -> closes agent-created tabs while protecting user tabs and the last remaining tab.

### Stable Error Codes & Privacy Invariants

- Error codes: `ref_stale` (re-run `snapshot`, never retry stale ref), `target_not_found`, `step_timeout`, `tunnel_rejected`, `cdp_error`, `invalid_program`, `connection_failed`, `control_revoked`, `dialog_not_open`, `dialog_timeout`, `cancelled`, `internal_error`.
- **Anti-Fingerprint & Sandbox Rules**:
  1. Never connect Playwright directly or send `Emulation.set*`, `Network.emulateNetworkConditions`, `Network.setUserAgentOverride`, `Browser.setDownloadBehavior`, `Page.setDownloadBehavior`, or `Browser.close` (all blocked at the server CDP tunnel).
  2. Never mix accounts across profiles; each profile enforces its own kernel `nftables` proxy firewall, timezone, locale, and font set.
  3. On CAPTCHA, 2FA, or native permission prompts, stop automated clicking and ask the user to complete verification in `http://127.0.0.1:__DEFAULT_PORT__/session/<profile_id>` (multi-viewer `CBSF` surface shares the live browser seamlessly without disconnecting).

## 4. Fixed Site Commands (`cbrowser-agent site`)

Prefer deterministic fixed site commands over hand-written `run` programs for covered sites:

```bash
cbrowser-agent site list                                # list all registered sites (aliases + network policy)
cbrowser-agent site info <site>                         # one site's capability metadata
cbrowser-agent site schema [site]                       # action parameter schemas (omit site for all)
cbrowser-agent site <site> <action> --profile <selector> [--confirm] [params...]
```

- **Explicit `--profile` is mandatory** on every site action (`prf_...`, `#<display_number>`, or unique profile name); missing returns `profile_required`. The framework never guesses a profile from local config.
- **JSON envelope by default**: success prints `{"ok": true, "data": ...}`; failure prints `{"ok": false, "error": {"code", "message", "details"?}}` and exits non-zero. Check `site schema <site>` before calling.
- **Confirmation & network gates**: irreversible/publishing actions require `--confirm` (publishing also `--publish`), otherwise `confirmation_required`; a network-policy precheck (`domestic_direct` vs `overseas_proxy`) returns `network_policy_mismatch` on mismatch. Same-profile calls are serialized (`profile_lock_conflict`) by default; concurrent-session adapters such as `gemini` and `claude` allow parallel multi-tab execution via `--new-tab` / `--target` (shared profile lock + short UI critical-section lock) while remaining mutually exclusive with non-concurrent adapters.
- **External adapters**: a fixed adapter can be overridden from a system temporary directory via `--adapter-dir <path>` or `CBROWSER_SITE_ADAPTER_DIR` (see section 5); load failures return `adapter_load_failed` and never modify the repository.
- **All 16 registered sites**: `douyin`, `bilibili`, `zhihu`, `xianyu`, `taobao`, `jd` (`domestic_direct`); `twitter`, `youtube`, `linux_do`, `v2ex`, `reddit`, `vcc` (alias `vcc_agency`), `flower` (alias `flower_yt`), `flow` (alias `google_flow`, Google Flow image/video generation), `gemini` (alias `google_gemini`, Google Gemini web chat & image upload/generation), `claude` (aliases `claude_ai`, `anthropic_claude`, Claude web chat, Effort levels, image/file uploads & Files download) (`overseas_proxy`). Per-site field experience lives in `assets/skills/cbrowser-agent/sites/<site>.md`.

## 5. Temporary-Directory Fallback: Run First, Report After

When any fixed script/CLI or this guide appears broken or wrong, do NOT edit repository production files in place and do NOT abandon the current task:

1. Create a system temporary workspace first (`mktemp -d`).
2. Write and run the corrected temporary script/skill there (for site-adapter bugs, prefer a temporary adapter module loaded via `--adapter-dir`) until the current task completes with verifiable results.
3. Only after the task finishes, report to the user: the concrete defect (file, symptom, root-cause evidence), the verified fix (temporary artifact path + key changes), and whether it should land in the repository. Do not write temporary artifacts into repository production paths without user confirmation.

## 6. Consolidating Site Experience into a Fixed Adapter

1. **Probe first**: run read-only/lightweight probes on the logged-in site; record routes, API/DOM shape, model/parameter limits and billing/download mechanics as findings/spike reports. Never guess unverified contracts.
2. **Reuse & de-hardcode review**: keep only repeatable, deterministic experience; strip every personal environment name, fixed profile/proxy, account and host path — fixed commands take only caller-supplied `--profile`/parameters.
3. **Contract design**: explicit `--profile`, JSON envelope, `--confirm`/`--publish` gates, network-policy precheck, serial lock, stable error codes and tri-state charge/status receipts, risk breaker, and "submitted-but-unknown is never auto-retried". User text (prompts) is passed through verbatim.
4. **Implement & verify**: adapter module + unit tests (parameter gates, four-way error classification, state machines, verbatim passthrough, no hardcoding), one-shot-per-step live verification in the designated test environment with de-identified evidence, and the full gate suite.
5. **Sync & clean up**: update the spec site entry, the SKILL.md index and `sites/<site>.md` (fixed command first, manual flow as fallback only), delete temporary probe scripts, and confirm no personal-environment residue remains.

[cbrowser-agent:skill] end of guide
""".replace("__DEFAULT_PORT__", str(DEFAULT_HTTPS_PORT))
