/**
 * t127 (p205 + p206):
 * - Replaces the retired `ClipboardPermissionHint.test.tsx` (deleted as a whole
 *   because Selkies focus-based `clipboard-read` permission prompting was retired
 *   with NativeSurfaceCanvas onPaste, and keeping that overlay caused permanent
 *   bottom-left occlusion in connected sessions).
 * - Verifies both single-pane and split-pane connected SessionPanes render zero
 *   clipboard permission overlays regardless of `navigator.permissions` state,
 *   and verifies SessionEntryPage + WindowPicker populate running environments
 *   from `status=running_exact`.
 */
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import "@testing-library/jest-dom/vitest";
import { act, fireEvent, render, screen, within } from "@testing-library/react";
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
import { SessionEntryPage } from "./SessionEntryPage";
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

beforeAll(() => {
  class ResizeObserverStub {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
  vi.stubGlobal("ResizeObserver", ResizeObserverStub);
});

function makeProfile(id: string, name: string): ProfileResponse {
  return {
    id,
    name,
    display_number: 1,
    fingerprint_seed: 123456,
    group_id: null,
    proxy_id: null,
    timezone: "Asia/Shanghai",
    locale: "zh-CN",
    screen_width: 1920,
    screen_height: 1080,
    include_cjk_fonts: true,
    geoip: true,
    clipboard_sync: true,
    color_scheme: "dark",
    fingerprint_platform: "windows",
    font_set_id: null,
    allow_extensions: false,
    extension_ids: [],
    set_google_default: true,
    capture_preview: true,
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
    display_number: 1,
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

describe("t127 workbench entry & zero obsolete clipboard permission overlay", () => {
  beforeEach(() => {
    localStorage.setItem("cbrowser.locale", "zh");
  });

  it("never renders sess-clipboard-hint on connected single or split panes even when permission is prompt or denied", async () => {
    for (const splitMode of [false, true]) {
      for (const permState of ["prompt", "denied", "granted"] as const) {
        Object.defineProperty(window, "isSecureContext", {
          value: true,
          configurable: true,
        });
        Object.defineProperty(navigator, "permissions", {
          value: {
            query: vi.fn(async () => ({
              state: permState,
              addEventListener: vi.fn(),
              removeEventListener: vi.fn(),
            })),
          },
          configurable: true,
        });

        const prof = makeProfile("p1", "US-ads");
        const rt = makeRuntime("p1");
        const client = {
          profiles: {
            get: vi.fn(async () => prof),
            getRuntime: vi.fn(async () => rt),
          },
        } as unknown as ApiClient;

        const queryClient = new QueryClient({
          defaultOptions: { queries: { retry: false } },
        });
        const collectionItem: ProfileCollectionItem = {
          ...prof,
          runtime: {
            desired_state: "running",
            observed_state: "running",
            config_version: 1,
            config_pending: false,
            state_revision: 2,
            runtime_instance_id: "inst-1",
            failure_count: 0,
            restart_blocked: false,
            last_started_at: rt.last_started_at,
            last_stopped_at: null,
            preview_captured_at: null,
            last_coordinator_error: null,
            updated_at: rt.updated_at,
          },
        };

        const { unmount } = render(
          <QueryClientProvider client={queryClient}>
            <I18nProvider>
              <ThemeProvider>
                <ToastProvider>
                  <ApiClientContext.Provider value={client}>
                    <MemoryRouter>
                      <SessionPane
                        id="p1"
                        profiles={[collectionItem]}
                        workbenchIds={["p1"]}
                        split={splitMode}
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

        await screen.findByTestId("sess-iframe");
        await act(async () => {
          await Promise.resolve();
        });

        expect(screen.queryByTestId("sess-clipboard-hint")).toBeNull();
        expect(screen.queryByText(/剪贴板访问将按需请求|剪贴板权限被拒绝/)).toBeNull();
        unmount();
      }
    }
  });

  it("populates SessionEntryPage list and WindowPicker when running_exact returns running items", async () => {
    const prof = makeProfile("p1", "US-ads");
    const rt = makeRuntime("p1");
    const onSelect = vi.fn();
    const client = {
      profiles: {
        listCollection: vi.fn(async (params: Record<string, unknown>) => ({
          total: params.status === "running_exact" ? 1 : 0,
          page: 1,
          page_size: 100,
          items:
            params.status === "running_exact"
              ? [
                  {
                    ...prof,
                    runtime: {
                      desired_state: "running",
                      observed_state: "running",
                      config_version: 1,
                      config_pending: false,
                      state_revision: 2,
                      runtime_instance_id: "inst-1",
                      failure_count: 0,
                      restart_blocked: false,
                      last_started_at: rt.last_started_at,
                      last_stopped_at: null,
                      preview_captured_at: null,
                      last_coordinator_error: null,
                      updated_at: rt.updated_at,
                    },
                  },
                ]
              : [],
        })),
      },
    } as unknown as ApiClient;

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
                  <SessionEntryPage onSelectWindows={onSelect} />
                </MemoryRouter>
              </ApiClientContext.Provider>
            </ToastProvider>
          </ThemeProvider>
        </I18nProvider>
      </QueryClientProvider>,
    );

    expect(await screen.findByText("US-ads")).toBeInTheDocument();
    fireEvent.click(screen.getByTestId("wb-picker"));
    const popover = await screen.findByTestId("wb-picker-popover");
    const checkbox = within(popover).getByRole("checkbox");
    fireEvent.click(checkbox);
    fireEvent.click(within(popover).getByTestId("wb-open"));
    expect(onSelect).toHaveBeenCalledWith(["p1"]);
  });
});
