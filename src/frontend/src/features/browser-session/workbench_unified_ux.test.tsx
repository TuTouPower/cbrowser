import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import "@testing-library/jest-dom/vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { I18nProvider, zh } from "../../i18n";
import { ThemeProvider } from "../../theme";
import { ToastProvider } from "../../shared/ui";
import type { ApiClient } from "../../shared/api/client";
import { ApiClientContext } from "../../shared/api/client_context";
import type {
  GroupResponse,
  ProfileCollectionItem,
  ProfileResponse,
  ProfileRuntimeResponse,
} from "../../shared/api/types";
import {
  SESS_AUDIO_TOGGLE,
  SESS_DETAILS_PANEL,
  SESS_DETAILS_TOGGLE,
  SESS_DIAG_TOGGLE,
  SESS_FOCUS_EXIT,
  SESS_FOCUS_TOOLBAR,
  SESS_HEADER,
  SESS_STOP,
  SESS_SWITCHER_TRIGGER,
  sessId,
} from "./session_keys";
import { SessionPage } from "./SessionPage";
import { SessionFocusProvider } from "./session_focus";
import { chooseWindows, rememberWorkbench } from "./workbench_state";

let narrowBelow1280 = false;

beforeAll(() => {
  if (!Element.prototype.scrollIntoView) {
    Element.prototype.scrollIntoView = () => undefined;
  }
  if (!HTMLElement.prototype.hasPointerCapture) {
    HTMLElement.prototype.hasPointerCapture = () => true;
  }
  if (!HTMLElement.prototype.setPointerCapture) {
    HTMLElement.prototype.setPointerCapture = () => undefined;
  }
  if (!HTMLElement.prototype.releasePointerCapture) {
    HTMLElement.prototype.releasePointerCapture = () => undefined;
  }
  if (!window.DOMRect) {
    vi.stubGlobal(
      "DOMRect",
      class {
        constructor(
          public x = 0,
          public y = 0,
          public width = 0,
          public height = 0,
        ) {}
        top = 0;
        left = 0;
        right = 0;
        bottom = 0;
        toJSON() {
          return {};
        }
      },
    );
  }
  if (!window.ResizeObserver) {
    vi.stubGlobal(
      "ResizeObserver",
      class {
        observe() {}
        unobserve() {}
        disconnect() {}
      },
    );
  }
  vi.stubGlobal("matchMedia", (query: string) => ({
    matches: query.includes("1279") ? narrowBelow1280 : false,
    media: query,
    addListener() {},
    removeListener() {},
    addEventListener() {},
    removeEventListener() {},
  }));
});

function makeProfile(id: string, name: string, groupId: string | null = null): ProfileCollectionItem {
  return {
    id,
    name,
    display_number: 1,
    fingerprint_seed: 101,
    group_id: groupId,
    proxy_id: null,
    timezone: "UTC",
    locale: "en-US",
    screen_width: 1920,
    screen_height: 1080,
    include_cjk_fonts: false,
    geoip: true,
    clipboard_sync: true,
    color_scheme: "light",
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
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    runtime: {
      desired_state: "running",
      observed_state: "running",
      config_version: 1,
      config_pending: id === "p1",
      state_revision: 1,
      runtime_instance_id: `inst-${id}`,
      failure_count: 0,
      restart_blocked: false,
      last_started_at: "2026-01-01T00:00:00Z",
      last_stopped_at: null,
      preview_captured_at: null,
      last_coordinator_error: null,
      updated_at: "2026-01-01T00:00:00Z",
    },
  };
}

function makeRuntime(id: string): ProfileRuntimeResponse {
  return {
    profile_id: id,
    display_number: 1,
    desired_state: "running",
    observed_state: "running",
    runtime_instance_id: `inst-${id}`,
    config_version: 1,
    config_pending: id === "p1",
    state_revision: 1,
    failure_count: 0,
    restart_blocked: false,
    last_exit_event_id: null,
    last_started_at: "2026-01-01T00:00:00Z",
    last_stopped_at: null,
    last_coordinator_error: null,
    transport: {
      profile_id: id,
      browser_state: "running",
      stream_state: "running",
      transport_state: "ready",
    },
    updated_at: "2026-01-01T00:00:00Z",
  };
}

function createApiStub() {
  const items = [
    makeProfile("p1", "Alpha", "g1"),
    makeProfile("p2", "Beta", "g1"),
    makeProfile("p3", "Gamma", null),
  ];
  const stopSpy = vi.fn(async (id: string) => ({
    ...makeRuntime(id),
    desired_state: "stopped" as const,
    observed_state: "stopped" as const,
  }));
  const client = {
    profiles: {
      list: vi.fn(async () => items as ProfileResponse[]),
      listCollection: vi.fn(async () => ({
        items,
        total: items.length,
        page: 1,
        page_size: 100,
      })),
      get: vi.fn(async (id: string) => items.find((p) => p.id === id) ?? items[0]!),
      getRuntime: vi.fn(async (id: string) => makeRuntime(id)),
      setDesiredState: vi.fn(async (id: string) => makeRuntime(id)),
      stop: stopSpy,
    },
    groups: {
      list: vi.fn(async () => [
        {
          id: "g1",
          name: "Shop Group",
          color: "blue",
          sort_order: 0,
          created_at: "2026-01-01T00:00:00Z",
          updated_at: "2026-01-01T00:00:00Z",
        },
      ] as GroupResponse[]),
    },
    proxies: { list: vi.fn(async () => []) },
    fontSets: {
      list: vi.fn(async () => ({ items: [], default_font_set_id: { windows: null, macos: null } })),
    },
    extensions: { list: vi.fn(async () => ({ items: [] })) },
    artifacts: { list: vi.fn(async () => []) },
  } as unknown as ApiClient;
  return { client, stopSpy, items };
}

function LocationDisplay() {
  const loc = useLocation();
  return <div data-testid="test-location">{loc.pathname + loc.search}</div>;
}

function renderUnified(initialEntry: string, client: ApiClient) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <I18nProvider>
        <ThemeProvider>
          <ToastProvider>
            <ApiClientContext.Provider value={client}>
              <SessionFocusProvider>
                <MemoryRouter initialEntries={[initialEntry]}>
                  <LocationDisplay />
                  <Routes>
                    <Route path="/session/:profileId?" element={<SessionPage />} />
                  </Routes>
                </MemoryRouter>
              </SessionFocusProvider>
            </ApiClientContext.Provider>
          </ToastProvider>
        </ThemeProvider>
      </I18nProvider>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
  localStorage.setItem("cbrowser.locale", "en");
  narrowBelow1280 = false;
});

describe("Unified Workbench Split UX (t121 AC-001..AC-008)", () => {
  it("AC-001: shares one unified header, auto-normalizes 2->1 back to /session/:id via picker, remove, and keep-only without remounting Canvas or stopping profiles", async () => {
    const { client, stopSpy } = createApiStub();
    renderUnified("/session/p1", client);

    await screen.findByTestId(SESS_HEADER);
    expect(screen.getByTestId("test-location")).toHaveTextContent("/session/p1");
    expect(screen.queryByTestId("wb-pane-header")).toBeNull();
    expect(screen.queryByTestId("wb-layout")).toBeNull();

    const paneP1 = screen.getByTestId("wb-pane");
    const canvasP1 = paneP1.querySelector("canvas")!;
    expect(canvasP1).not.toBeNull();

    // Expand 1 -> 2 panes via WindowPicker
    fireEvent.click(await screen.findByTestId("wb-picker"));
    const pickerPopover = await screen.findByTestId("wb-picker-popover");
    fireEvent.click(within(pickerPopover).getByRole("checkbox", { name: "Beta" }));
    fireEvent.click(within(pickerPopover).getByTestId("wb-open"));

    await waitFor(() =>
      expect(screen.getByTestId("test-location")).toHaveTextContent("/session?view=split"),
    );
    expect(screen.getAllByTestId("wb-pane")).toHaveLength(2);
    expect(screen.getAllByTestId(SESS_HEADER)).toHaveLength(1);
    expect(screen.getByTestId("wb-layout")).toBeInTheDocument();
    expect(
      document.querySelector('[data-testid="wb-pane"][data-profile="p1"] canvas'),
    ).toBe(canvasP1);

    // Path 1: Deselect Beta in WindowPicker down to 1 -> auto-normalizes to /session/p1
    fireEvent.click(screen.getByTestId("wb-picker"));
    const pop2 = await screen.findByTestId("wb-picker-popover");
    fireEvent.click(within(pop2).getByRole("checkbox", { name: "Beta" }));
    fireEvent.click(within(pop2).getByTestId("wb-open"));

    await waitFor(() =>
      expect(screen.getByTestId("test-location")).toHaveTextContent("/session/p1"),
    );
    expect(screen.queryByTestId("wb-pane-header")).toBeNull();
    expect(screen.queryByTestId("wb-layout")).toBeNull();
    expect(
      document.querySelector('[data-testid="wb-pane"][data-profile="p1"] canvas'),
    ).toBe(canvasP1);

    // Path 2: Re-add Beta, then click Beta's pane remove button -> auto-normalizes to /session/p1
    fireEvent.click(screen.getByTestId("wb-picker"));
    fireEvent.click(
      within(await screen.findByTestId("wb-picker-popover")).getByRole("checkbox", {
        name: "Beta",
      }),
    );
    fireEvent.click(screen.getByTestId("wb-open"));
    await waitFor(() => expect(screen.getAllByTestId("wb-pane")).toHaveLength(2));

    const betaPane = document.querySelector(
      '[data-testid="wb-pane"][data-profile="p2"]',
    ) as HTMLElement;
    fireEvent.click(within(betaPane).getByTestId("wb-pane-remove"));
    await waitFor(() =>
      expect(screen.getByTestId("test-location")).toHaveTextContent("/session/p1"),
    );
    expect(
      document.querySelector('[data-testid="wb-pane"][data-profile="p1"] canvas'),
    ).toBe(canvasP1);

    // Path 3: Re-add Beta, then pick "Keep only this window" from Alpha's more menu -> /session/p1
    fireEvent.click(screen.getByTestId("wb-picker"));
    fireEvent.click(
      within(await screen.findByTestId("wb-picker-popover")).getByRole("checkbox", {
        name: "Beta",
      }),
    );
    fireEvent.click(screen.getByTestId("wb-open"));
    await waitFor(() => expect(screen.getAllByTestId("wb-pane")).toHaveLength(2));

    const alphaPane = document.querySelector(
      '[data-testid="wb-pane"][data-profile="p1"]',
    ) as HTMLElement;
    const menuTrigger = within(alphaPane).getByTestId("wb-actions");
    fireEvent.pointerDown(menuTrigger, { button: 0, ctrlKey: false });
    fireEvent.click(menuTrigger);
    fireEvent.click(await screen.findByRole("menuitem", { name: /Keep only this window/i }));

    await waitFor(() =>
      expect(screen.getByTestId("test-location")).toHaveTextContent("/session/p1"),
    );
    expect(
      document.querySelector('[data-testid="wb-pane"][data-profile="p1"] canvas'),
    ).toBe(canvasP1);
    expect(stopSpy).not.toHaveBeenCalled();
  });

  it("AC-002 & AC-004: binds unified header & details panel to active pane, isolates mute/diagnostics per pane, and switches between docked (>=1280) and drawer (<1280)", async () => {
    const { client } = createApiStub();
    rememberWorkbench(chooseWindows(null, ["p1", "p2"]));
    const { unmount } = renderUnified("/session?view=split", client);

    const header = await screen.findByTestId(SESS_HEADER);
    await waitFor(() =>
      expect(within(header).getByTestId(SESS_SWITCHER_TRIGGER)).toHaveTextContent("Alpha"),
    );
    expect(within(header).getByTestId("sess-apply-pending")).toBeInTheDocument();

    // Open details panel (>=1280px -> docked)
    fireEvent.click(within(header).getByTestId(SESS_DETAILS_TOGGLE));
    expect(await screen.findByTestId("sess-details-dock")).toBeInTheDocument();
    expect(screen.getByTestId("sess-details-active-target")).toHaveTextContent("Alpha");

    // Mute p1 and open diagnostics on p1 -> isolated to p1 only
    fireEvent.click(within(header).getByTestId(SESS_AUDIO_TOGGLE));
    fireEvent.click(within(header).getByTestId(SESS_DIAG_TOGGLE));
    const p1El = document.querySelector('[data-testid="wb-pane"][data-profile="p1"]') as HTMLElement;
    const p2El = document.querySelector('[data-testid="wb-pane"][data-profile="p2"]') as HTMLElement;
    expect(within(p1El).getByTestId("wb-pane-muted-badge")).toBeInTheDocument();
    expect(within(p1El).getByTestId(sessId("diag", "overlay"))).toBeInTheDocument();
    expect(within(p2El).queryByTestId("wb-pane-muted-badge")).toBeNull();
    expect(within(p2El).queryByTestId(sessId("diag", "overlay"))).toBeNull();

    // Click Beta's canvas surface to focus p2 -> header & details immediately switch to Beta!
    fireEvent.mouseDown(p2El.querySelector("canvas")!);
    await waitFor(() =>
      expect(within(header).getByTestId(SESS_SWITCHER_TRIGGER)).toHaveTextContent("Beta"),
    );
    expect(within(header).queryByTestId("sess-apply-pending")).toBeNull();
    expect(within(header).getByTestId(SESS_AUDIO_TOGGLE)).toHaveAttribute("aria-pressed", "false");
    expect(within(header).getByTestId(SESS_DIAG_TOGGLE)).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByTestId("sess-details-active-target")).toHaveTextContent("Beta");
    unmount();

    // Narrow (<1280px) multi-pane -> details panel renders as overlay drawer and closes on backdrop click
    narrowBelow1280 = true;
    renderUnified("/session?view=split", client);
    await screen.findByTestId(SESS_HEADER);
    expect(await screen.findByTestId("sess-details-drawer")).toBeInTheDocument();
    fireEvent.click(screen.getByTestId("sess-details-backdrop"));
    await waitFor(() => expect(screen.queryByTestId(SESS_DETAILS_PANEL)).toBeNull());
    expect(localStorage.getItem("cbrowser.session.details_open")).toBe("0");
  });

  it("AC-003 & AC-005: supports two-zone EnvironmentSwitcher (focus vs replace active pane) and multi-pane anchored stop confirmation", async () => {
    const { client, stopSpy } = createApiStub();
    rememberWorkbench(chooseWindows(null, ["p1", "p2"]));
    renderUnified("/session?view=split", client);

    const header = await screen.findByTestId(SESS_HEADER);
    await waitFor(() =>
      expect(within(header).getByTestId(SESS_SWITCHER_TRIGGER)).toHaveTextContent("Alpha"),
    );
    const p1Canvas = document.querySelector(
      '[data-testid="wb-pane"][data-profile="p1"] canvas',
    );

    // Open EnvironmentSwitcher -> 2 zones
    fireEvent.click(within(header).getByTestId(SESS_SWITCHER_TRIGGER));
    const wbZone = await screen.findByTestId("sess-switcher-zone-workbench");
    const otherZone = screen.getByTestId("sess-switcher-zone-others");
    expect(within(wbZone).getByTestId(sessId("switcher-item", "p2"))).toBeInTheDocument();
    expect(within(otherZone).getByTestId(sessId("switcher-item", "p3"))).toBeInTheDocument();

    // Click Beta in workbench zone -> focuses p2 without changing membership
    fireEvent.click(within(wbZone).getByTestId(sessId("switcher-item", "p2")));
    await waitFor(() =>
      expect(within(header).getByTestId(SESS_SWITCHER_TRIGGER)).toHaveTextContent("Beta"),
    );
    expect(screen.getAllByTestId("wb-pane")).toHaveLength(2);

    // Re-open switcher and click Gamma in other zone -> replaces active pane p2 with p3!
    fireEvent.click(within(header).getByTestId(SESS_SWITCHER_TRIGGER));
    fireEvent.click(
      within(await screen.findByTestId("sess-switcher-zone-others")).getByTestId(
        sessId("switcher-item", "p3"),
      ),
    );
    await waitFor(() =>
      expect(within(header).getByTestId(SESS_SWITCHER_TRIGGER)).toHaveTextContent("Gamma"),
    );
    expect(document.querySelector('[data-testid="wb-pane"][data-profile="p3"]')).not.toBeNull();
    expect(document.querySelector('[data-testid="wb-pane"][data-profile="p2"]')).toBeNull();
    expect(
      document.querySelector('[data-testid="wb-pane"][data-profile="p1"] canvas'),
    ).toBe(p1Canvas);

    // Multi-pane Stop button opens confirmation popover first (cancel = 0 calls, confirm = stops only Gamma)
    fireEvent.click(within(header).getByTestId(SESS_STOP));
    const confirmPop = await screen.findByTestId("sess-stop-confirm-popover");
    expect(confirmPop).toHaveTextContent("Gamma");
    expect(stopSpy).not.toHaveBeenCalled();

    fireEvent.click(within(confirmPop).getByTestId("sess-stop-cancel"));
    expect(stopSpy).not.toHaveBeenCalled();

    fireEvent.click(within(header).getByTestId(SESS_STOP));
    fireEvent.click(
      within(await screen.findByTestId("sess-stop-confirm-popover")).getByTestId(
        "sess-stop-confirm",
      ),
    );
    await waitFor(() => expect(stopSpy).toHaveBeenCalledTimes(1));
    expect(stopSpy).toHaveBeenCalledWith("p3", expect.anything());
  });

  it("AC-006: separates temporary Enlarge (keeps header/details + restore bar) from Focus Mode (fullscreen split array, ignores Esc, exits via top hotzone)", async () => {
    const { client } = createApiStub();
    rememberWorkbench(chooseWindows(null, ["p1", "p2"]));
    renderUnified("/session?view=split", client);

    const header = await screen.findByTestId(SESS_HEADER);
    const p2Pane = document.querySelector(
      '[data-testid="wb-pane"][data-profile="p2"]',
    ) as HTMLElement;

    // 1. Temporary Enlarge on p2
    fireEvent.click(within(p2Pane).getByTestId("wb-pane-enlarge"));
    expect(await screen.findByTestId("wb-enlarged-banner")).toHaveTextContent("Beta");
    expect(header).toBeVisible();
    expect(p2Pane.style.width).toBe("100%");
    const p1Pane = document.querySelector(
      '[data-testid="wb-pane"][data-profile="p1"]',
    ) as HTMLElement;
    expect(p1Pane.className).toContain("invisible");

    // Restore from banner
    fireEvent.click(screen.getByTestId("wb-enlarged-restore"));
    expect(screen.queryByTestId("wb-enlarged-banner")).toBeNull();
    expect(p2Pane.style.width).toBe("50%");
    expect(p1Pane.className).not.toContain("invisible");

    // 2. Focus Mode in multi-pane -> hides header, keeps BOTH panes visible, Esc does NOT exit
    fireEvent.click(within(header).getByTestId("sess-focus-toggle"));
    expect(header.parentElement?.className).toContain("hidden");
    expect(p1Pane.className).not.toContain("invisible");
    expect(p2Pane.className).not.toContain("invisible");

    fireEvent.keyDown(document, { key: "Escape" });
    expect(header.parentElement?.className).toContain("hidden");

    fireEvent.mouseEnter(screen.getByTestId("sess-focus-hotzone"));
    expect(screen.getByTestId(SESS_FOCUS_TOOLBAR)).toBeInTheDocument();
    fireEvent.click(screen.getByTestId(SESS_FOCUS_EXIT));
    expect(header.parentElement?.className).not.toContain("hidden");
  });

  it("AC-007 & AC-008: supports live split divider drag/double-click/keyboard resize, pane header drag swap & 4-edge dock preview, and zh localization", async () => {
    localStorage.setItem("cbrowser.locale", "zh");
    const { client } = createApiStub();
    rememberWorkbench(chooseWindows(null, ["p1", "p2"]));
    renderUnified("/session?view=split", client);

    await screen.findByTestId(SESS_HEADER);
    const stage = screen.getByTestId("wb-stage");
    vi.spyOn(stage, "getBoundingClientRect").mockReturnValue({
      x: 0,
      y: 0,
      left: 0,
      top: 0,
      width: 1000,
      height: 600,
      right: 1000,
      bottom: 600,
      toJSON: () => ({}),
    } as DOMRect);

    expect(screen.getAllByTestId("wb-surface-frame")).toHaveLength(2);

    // 1. Live divider keyboard step, pointer drag, and double-click equalize
    const divider = screen.getByTestId("wb-divider-0");
    expect(divider).toHaveAttribute("aria-valuenow", "50");
    fireEvent.keyDown(divider, { key: "ArrowRight" });
    expect(divider).toHaveAttribute("aria-valuenow", "55");

    fireEvent.pointerDown(divider, { pointerId: 1, clientX: 550, clientY: 300 });
    fireEvent.pointerMove(divider, { pointerId: 1, clientX: 700, clientY: 300 });
    fireEvent.pointerUp(divider, { pointerId: 1, clientX: 700, clientY: 300 });
    expect(divider).toHaveAttribute("aria-valuenow", "70");

    fireEvent.doubleClick(divider);
    expect(divider).toHaveAttribute("aria-valuenow", "50");

    // 2. Drag p1 header onto p2 center (swap) and bottom edge (dock)
    const p1Header = within(
      document.querySelector('[data-testid="wb-pane"][data-profile="p1"]') as HTMLElement,
    ).getByTestId("wb-pane-header");
    const dataTransfer = {
      effectAllowed: "move",
      setData: vi.fn(),
      getData: vi.fn(() => "p1"),
    };

    fireEvent.dragStart(p1Header, { dataTransfer });
    const dropTargetP2 = await screen.findByTestId("wb-drop-zone-p2");
    vi.spyOn(dropTargetP2, "getBoundingClientRect").mockReturnValue({
      x: 500,
      y: 0,
      left: 500,
      top: 0,
      width: 500,
      height: 600,
      right: 1000,
      bottom: 600,
      toJSON: () => ({}),
    } as DOMRect);

    fireEvent(
      dropTargetP2,
      new MouseEvent("dragover", { bubbles: true, cancelable: true, clientX: 750, clientY: 300 }),
    );
    expect(screen.getByTestId("wb-drop-preview")).toHaveTextContent(zh.wbCenter);
    fireEvent(
      dropTargetP2,
      new MouseEvent("drop", { bubbles: true, cancelable: true, clientX: 750, clientY: 300 }),
    );

    const p1AfterSwap = document.querySelector(
      '[data-testid="wb-pane"][data-profile="p1"]',
    ) as HTMLElement;
    expect(p1AfterSwap.style.left).toBe("50%");

    fireEvent.dragStart(
      within(p1AfterSwap).getByTestId("wb-pane-header"),
      { dataTransfer },
    );
    const dropTargetP2Again = await screen.findByTestId("wb-drop-zone-p2");
    vi.spyOn(dropTargetP2Again, "getBoundingClientRect").mockReturnValue({
      x: 0,
      y: 0,
      left: 0,
      top: 0,
      width: 500,
      height: 600,
      right: 500,
      bottom: 600,
      toJSON: () => ({}),
    } as DOMRect);
    fireEvent(
      dropTargetP2Again,
      new MouseEvent("dragover", { bubbles: true, cancelable: true, clientX: 250, clientY: 580 }),
    );
    expect(screen.getByTestId("wb-drop-preview")).toHaveTextContent(zh.wbBottom);
    fireEvent(
      dropTargetP2Again,
      new MouseEvent("drop", { bubbles: true, cancelable: true, clientX: 250, clientY: 580 }),
    );

    expect(p1AfterSwap.style.top).toBe("50%");
    expect(p1AfterSwap.style.height).toBe("50%");

    // 3. Drag onto self or cancel outside canvas preserves layout unchanged
    fireEvent.dragStart(
      within(p1AfterSwap).getByTestId("wb-pane-header"),
      { dataTransfer },
    );
    expect(screen.queryByTestId("wb-drop-zone-p1")).toBeNull();
    fireEvent.dragEnd(within(p1AfterSwap).getByTestId("wb-pane-header"));
    expect(screen.queryByTestId("wb-drop-preview")).toBeNull();
    expect(p1AfterSwap.style.top).toBe("50%");
    expect(p1AfterSwap.style.height).toBe("50%");
  });
});
