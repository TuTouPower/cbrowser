"""Self-contained CLI usage and JSON action-program guide for ``cbrowser-agent skill``."""

from __future__ import annotations

from cbrowser.next_core.state_store import DEFAULT_HTTPS_PORT

SKILL_GUIDE_TEXT = """# cbrowser-agent CLI & Privacy Browser Automation Guide

`cbrowser-agent` is the unified host CLI for operating BOTH:
1. **`cbrowser` Control Plane** — isolated privacy profiles, proxy exit-IPs, sandbox lifecycle, `cbat_` tokens, X11 desktop previews, and `/exchange` file transfers.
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
cbrowser-agent profiles preview "US-Account-01" --out /tmp/desktop.png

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

[cbrowser-agent:skill] end of guide
""".replace("__DEFAULT_PORT__", str(DEFAULT_HTTPS_PORT))
