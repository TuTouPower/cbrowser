import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import "@testing-library/jest-dom/vitest";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { I18nProvider } from "../../i18n";
import { ThemeProvider } from "../../theme";
import { ToastProvider } from "../../shared/ui";
import type { ApiClient } from "../../shared/api/client";
import { ApiClientContext } from "../../shared/api/client_context";
import type {
  ProfileCollectionItem,
  ProfileResponse,
  ProfileRuntimeResponse,
} from "../../shared/api/types";
import { SessionPane } from "./session_pane";

vi.mock("./useBrowserSession", () => ({
  useBrowserSession: () => ({
    stage: "connected",
    reloadKey: 0,
    audioMuted: false,
    errorMessage: null,
    diagnosticsSource: null,
    diagnostics: {
      stage: "connected",
      connectionState: "connected",
      iceConnectionState: "connected",
      signalingState: "stable",
      framesDecoded: 10,
      keyFramesDecoded: 1,
      packetsLost: 0,
      packetsReceived: 10,
      roundTripTime: 0.01,
      audioStatus: "normal",
      selectedPair: null,
      errorMessage: null,
    },
    reconnect: vi.fn(),
    toggleAudio: vi.fn(),
  }),
}));

class FakeSurfaceSocket {
  static instances: FakeSurfaceSocket[] = [];
  static readonly OPEN = 1;
  readyState = FakeSurfaceSocket.OPEN;
  binaryType = "arraybuffer";
  sent: Record<string, unknown>[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((ev: { data: unknown }) => void) | null = null;
  onerror: (() => void) | null = null;
  onclose: (() => void) | null = null;

  constructor() {
    FakeSurfaceSocket.instances.push(this);
  }

  send(raw: string): void {
    this.sent.push(JSON.parse(raw) as Record<string, unknown>);
  }

  close(): void {
    this.readyState = 3;
  }
}

beforeAll(() => {
  vi.stubGlobal("WebSocket", FakeSurfaceSocket);
});

function makeProfile(id: string): ProfileResponse {
  return {
    id,
    name: "BHND",
    display_number: 5,
    fingerprint_seed: 123456,
    group_id: null,
    proxy_id: null,
    timezone: "Asia/Shanghai",
    locale: "zh-CN",
    screen_width: 1920,
    screen_height: 1080,
    clipboard_sync: true,
    color_scheme: "dark",
    fingerprint_platform: "windows",
    font_set_id: null,
    allow_extensions: false,
    extension_ids: [],
    set_google_default: true,
    disable_idle_sleep: false,
    restore_session: true,
    mute_audio: false,
    notes: null,
    user_data_dir: `/data/${id}`,
    sort_order: 0,
    current_config_version: 1,
    created_at: "2026-12-01T00:00:00Z",
    updated_at: "2026-12-01T00:00:00Z",
  };
}

function makeRuntime(id: string): ProfileRuntimeResponse {
  return {
    profile_id: id,
    display_number: 5,
    desired_state: "running",
    observed_state: "running",
    runtime_instance_id: "inst-1",
    config_version: 1,
    config_pending: false,
    state_revision: 2,
    failure_count: 0,
    restart_blocked: false,
    last_exit_event_id: null,
    last_started_at: "2026-12-05T00:00:00Z",
    last_stopped_at: null,
    last_coordinator_error: null,
    updated_at: "2026-12-05T00:00:00Z",
  };
}

describe("t0418 session clipboard write failure toast", () => {
  const origSecure = Object.getOwnPropertyDescriptor(window, "isSecureContext");
  const origClipboard = Object.getOwnPropertyDescriptor(navigator, "clipboard");
  const origExecCommand = document.execCommand;

  beforeEach(() => {
    FakeSurfaceSocket.instances = [];
    localStorage.setItem("cbrowser.locale", "zh");
  });

  afterEach(() => {
    document.execCommand = origExecCommand;
    if (origSecure) Object.defineProperty(window, "isSecureContext", origSecure);
    if (origClipboard) Object.defineProperty(navigator, "clipboard", origClipboard);
  });

  it("shows a 3-second in-app toast for insecure context and denied clipboard writes", async () => {
    Object.defineProperty(window, "isSecureContext", {
      value: false,
      configurable: true,
    });
    Object.defineProperty(navigator, "clipboard", {
      value: undefined,
      configurable: true,
    });
    const profile = makeProfile("p5");
    const runtime = makeRuntime("p5");
    const client = {
      profiles: {
        get: vi.fn(async () => profile),
        getRuntime: vi.fn(async () => runtime),
      },
    } as unknown as ApiClient;
    const collectionItem: ProfileCollectionItem = {
      ...profile,
      runtime: {
        desired_state: "running",
        observed_state: "running",
        config_version: 1,
        config_pending: false,
        state_revision: 2,
        runtime_instance_id: "inst-1",
        failure_count: 0,
        restart_blocked: false,
        last_started_at: runtime.last_started_at,
        last_stopped_at: null,
        last_coordinator_error: null,
        updated_at: runtime.updated_at,
      },
    };
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    render(
      <QueryClientProvider client={queryClient}>
        <I18nProvider>
          <ThemeProvider>
            <ToastProvider>
              <ApiClientContext.Provider value={client}>
                <MemoryRouter>
                  <SessionPane
                    id="p5"
                    profiles={[collectionItem]}
                    workbenchIds={["p5"]}
                    split={false}
                    active={true}
                    enlarged={false}
                    focusMode={false}
                    diagnosticsOpen={false}
                    onCloseDiagnostics={() => undefined}
                    onActivate={() => undefined}
                    onEnlarge={() => undefined}
                    onRemove={() => undefined}
                    onKeepOnly={() => undefined}
                    onReplaceWith={() => undefined}
                    onSnapshotChange={() => undefined}
                  />
                </MemoryRouter>
              </ApiClientContext.Provider>
            </ToastProvider>
          </ThemeProvider>
        </I18nProvider>
      </QueryClientProvider>,
    );
    const canvas = (await screen.findByTestId("sess-iframe")).querySelector("canvas")!;
    const sock = FakeSurfaceSocket.instances.at(-1)!;
    act(() => {
      sock.onopen?.();
    });
    fireEvent.mouseDown(canvas, { clientX: 10, clientY: 10, button: 0 });
    act(() => {
      sock.onmessage?.({
        data: JSON.stringify({ type: "clipboard_update", text: "https://example.com/link" }),
      });
    });
    expect(await screen.findByTestId("toast-item")).toHaveTextContent(
      "远端已复制，但当前页面不是安全上下文，无法写入本机剪贴板。请改用 127.0.0.1 或 HTTPS 访问。",
    );

    Object.defineProperty(window, "isSecureContext", {
      value: true,
      configurable: true,
    });
    Object.defineProperty(navigator, "clipboard", {
      value: {
        writeText: vi.fn(async () => {
          throw new DOMException("NotAllowedError");
        }),
        readText: vi.fn(async () => ""),
      },
      configurable: true,
    });
    document.execCommand = vi.fn(() => false);
    await act(async () => {
      sock.onmessage?.({
        data: JSON.stringify({ type: "clipboard_update", text: "https://example.com/denied" }),
      });
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(await screen.findByTestId("toast-item")).toHaveTextContent(
      "远端已复制，但浏览器拒绝写入本机剪贴板。请检查剪贴板权限后重试。",
    );
  });
});
