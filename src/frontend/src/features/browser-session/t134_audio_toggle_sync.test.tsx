import "@testing-library/jest-dom/vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import { flushSync } from "react-dom";
import { MemoryRouter, Route, Routes } from "react-router";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { I18nProvider } from "../../i18n";
import type { ApiClient } from "../../shared/api/client";
import { ApiClientContext } from "../../shared/api/client_context";
import type { ProfileResponse, ProfileRuntimeResponse } from "../../shared/api/types";
import { ToastProvider } from "../../shared/ui";
import { ThemeProvider } from "../../theme";
import { SessionPage } from "./SessionPage";
import { SessionFocusProvider } from "./session_focus";
import { SESS_AUDIO_TOGGLE, SESS_HEADER } from "./session_keys";

beforeAll(() => {
  class ResizeObserverStub {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
  vi.stubGlobal("ResizeObserver", ResizeObserverStub);
  if (!Element.prototype.scrollIntoView) {
    Element.prototype.scrollIntoView = () => undefined;
  }
});

beforeEach(() => {
  sessionStorage.clear();
  localStorage.clear();
  class StubWebSocket {
    static readonly OPEN = 1;
    readyState = StubWebSocket.OPEN;
    binaryType = "arraybuffer";
    send = vi.fn();
    close = vi.fn();
    addEventListener = vi.fn();
    removeEventListener = vi.fn();
  }
  vi.stubGlobal("WebSocket", StubWebSocket);
});

function makeRealSessionClient(): ApiClient {
  const profile: ProfileResponse = {
    id: "p_audio_1",
    display_number: 1,
    name: "Audio Sync Profile",
    fingerprint_seed: 1001,
    group_id: null,
    proxy_id: null,
    fingerprint_platform: "windows",
    font_set_id: "fs_1",
    screen_width: 1280,
    screen_height: 720,
    timezone: null,
    effective_timezone: "Asia/Shanghai",
    timezone_source: "host",
    locale: "zh-CN",
    color_scheme: "light",
    allow_extensions: false,
    extension_ids: [],
    set_google_default: true,
    capture_preview: true,
    disable_idle_sleep: false,
    restore_session: false,
    mute_audio: false,
    clipboard_sync: false,
    notes: null,
    user_data_dir: "/data/storage/profiles/p_audio_1",
    sort_order: 0,
    current_config_version: 1,
    created_at: "2026-12-06T00:00:00Z",
    updated_at: "2026-12-06T00:00:00Z",
  };
  const runtime: ProfileRuntimeResponse = {
    profile_id: "p_audio_1",
    display_number: 1,
    desired_state: "running",
    observed_state: "running",
    config_version: 1,
    config_pending: false,
    runtime_instance_id: "inst_1",
    state_revision: 1,
    failure_count: 0,
    restart_blocked: false,
    last_exit_event_id: null,
    last_started_at: "2026-12-06T00:00:00Z",
    last_stopped_at: null,
    browser_product: "Chrome/146",
    browser_user_agent: "Mozilla/5.0",
    font_set_id: "fs_1",
    missing_fonts: [],
    last_coordinator_error: null,
    transport: null,
    updated_at: "2026-12-06T00:00:00Z",
  };
  return {
    profiles: {
      get: vi.fn(async () => profile),
      getRuntime: vi.fn(async () => runtime),
      listCollection: vi.fn(async () => ({
        items: [],
        total: 0,
        page: 1,
        page_size: 200,
      })),
      setDesiredState: vi.fn(async () => runtime),
      stop: vi.fn(async () => runtime),
      restart: vi.fn(async () => runtime),
    },
    groups: { list: vi.fn(async () => []) },
    proxies: { list: vi.fn(async () => []) },
    fontSets: {
      list: vi.fn(async () => ({ items: [], default_font_set_id: {} })),
    },
    artifacts: {
      list: vi.fn(async () => ({ items: [] })),
    },
  } as unknown as ApiClient;
}

describe("t134 SessionPane -> SessionHeader synchronous audioMuted commit sync (p207)", () => {
  it("updates SessionHeader aria-pressed within the same commit before passive effects flush", async () => {
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    const client = makeRealSessionClient();

    render(
      <QueryClientProvider client={queryClient}>
        <ApiClientContext.Provider value={client}>
          <ThemeProvider>
            <I18nProvider>
              <ToastProvider>
                <SessionFocusProvider>
                  <MemoryRouter initialEntries={["/session/p_audio_1"]}>
                    <Routes>
                      <Route
                        path="/session/:profileId"
                        element={<SessionPage />}
                      />
                    </Routes>
                  </MemoryRouter>
                </SessionFocusProvider>
              </ToastProvider>
            </I18nProvider>
          </ThemeProvider>
        </ApiClientContext.Provider>
      </QueryClientProvider>,
    );

    const header = await screen.findByTestId(SESS_HEADER);
    const audioBtn = await within(header).findByTestId(SESS_AUDIO_TOGGLE);
    expect(audioBtn).toHaveAttribute("aria-pressed", "false");

    // flushSync executes React's render + layout effects (commit phase)
    // WITHOUT flushing passive useEffect callbacks, reproducing a real
    // browser's first post-click paint frame deterministically.
    flushSync(() => {
      audioBtn.click();
    });
    expect(audioBtn).toHaveAttribute("aria-pressed", "true");

    flushSync(() => {
      audioBtn.click();
    });
    expect(audioBtn).toHaveAttribute("aria-pressed", "false");
  });
});
