import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import "@testing-library/jest-dom/vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { SettingsDialog } from "./SettingsDialog";
import type { ApiClient } from "../../shared/api/client";
import { ApiClientContext } from "../../shared/api/client_context";
import { I18nProvider, en, zh } from "../../i18n";
import { ThemeProvider } from "../../theme";

vi.mock("../auth/useAuth", () => ({
  useAuth: () => ({ logout: vi.fn(async () => undefined) }),
}));

function makeClient(initial = { enabled: true, minutes: 15 }) {
  let state = { theme: "dark" as const, locale: "zh" as const, idle_sleep_enabled: initial.enabled, idle_sleep_minutes: initial.minutes };
  const get = vi.fn(async () => ({ ...state }));
  const update = vi.fn(async (patch: Record<string, unknown>) => {
    state = { ...state, ...patch };
    return { ...state };
  });
  const client = {
    health: { check: vi.fn(async () => undefined) },
    fontSets: {
      list: vi.fn(async () => ({
        items: [],
        default_font_set_id: { windows: null, macos: null },
      })),
    },
    extensions: { list: vi.fn(async () => ({ items: [] })) },
    settings: { get, update },
  } as unknown as ApiClient;
  return { client, get, update };
}

function renderDialog(client: ApiClient, open = true) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return {
    queryClient,
    ...render(
      <I18nProvider>
        <ThemeProvider>
          <QueryClientProvider client={queryClient}>
            <ApiClientContext.Provider value={client}>
              <MemoryRouter>
                <SettingsDialog open={open} onOpenChange={() => undefined} />
              </MemoryRouter>
            </ApiClientContext.Provider>
          </QueryClientProvider>
        </ThemeProvider>
      </I18nProvider>,
    ),
  };
}

describe("idle auto-sleep settings block in SettingsDialog (t119 AC-002)", () => {
  beforeEach(() => {
    localStorage.setItem("cbrowser.locale", "zh");
  });

  afterEach(() => {
    localStorage.clear();
    vi.restoreAllMocks();
  });

  it("loads persisted toggle and minutes, disables minutes input on off while keeping value, validates bounds, and saves", async () => {
    const { client, update } = makeClient({ enabled: true, minutes: 20 });
    const { rerender, queryClient } = renderDialog(client, true);

    const toggle = await screen.findByRole("switch", {
      name: /空闲自动休眠|idle auto-sleep/i,
    });
    const minutesInput = screen.getByTestId(
      "settings-idle-sleep-minutes",
    ) as HTMLInputElement;

    expect(toggle).toHaveAttribute("aria-checked", "true");
    expect(minutesInput).toHaveValue(20);
    expect(minutesInput).not.toBeDisabled();

    // Editing minutes draft and toggling switch off preserves the un-saved draft 37
    fireEvent.change(minutesInput, { target: { value: "37" } });
    fireEvent.click(toggle);
    await waitFor(() =>
      expect(update).toHaveBeenCalledWith({ idle_sleep_enabled: false }),
    );
    expect(toggle).toHaveAttribute("aria-checked", "false");
    expect(minutesInput).toBeDisabled();
    expect(minutesInput).toHaveValue(37);

    // Toggling back on restores active minutes input with preserved draft 37
    fireEvent.click(toggle);
    await waitFor(() =>
      expect(update).toHaveBeenCalledWith({ idle_sleep_enabled: true }),
    );
    expect(minutesInput).not.toBeDisabled();
    expect(minutesInput).toHaveValue(37);

    // Invalid minutes (0 / 1441 / decimal 1.5 / empty "") show validation feedback and block PATCH
    const saveBtn = screen.getByTestId("settings-idle-sleep-save");
    for (const invalid of ["0", "1441", "1.5", ""]) {
      fireEvent.change(minutesInput, { target: { value: invalid } });
      fireEvent.click(saveBtn);
      expect(await screen.findByTestId("settings-idle-sleep-error")).toBeInTheDocument();
      expect(update).toHaveBeenCalledTimes(2);
    }

    // Valid minutes update persists, and genuine close (open={false}) -> unmount -> reopen (open={true}) echoes 45
    fireEvent.change(minutesInput, { target: { value: "45" } });
    fireEvent.click(saveBtn);
    await waitFor(() =>
      expect(update).toHaveBeenCalledWith({ idle_sleep_minutes: 45 }),
    );

    rerender(
      <I18nProvider>
        <ThemeProvider>
          <QueryClientProvider client={queryClient}>
            <ApiClientContext.Provider value={client}>
              <MemoryRouter>
                <SettingsDialog open={false} onOpenChange={() => undefined} />
              </MemoryRouter>
            </ApiClientContext.Provider>
          </QueryClientProvider>
        </ThemeProvider>
      </I18nProvider>,
    );
    await waitFor(() =>
      expect(screen.queryByTestId("settings-idle-sleep")).toBeNull(),
    );

    rerender(
      <I18nProvider>
        <ThemeProvider>
          <QueryClientProvider client={queryClient}>
            <ApiClientContext.Provider value={client}>
              <MemoryRouter>
                <SettingsDialog open={true} onOpenChange={() => undefined} />
              </MemoryRouter>
            </ApiClientContext.Provider>
          </QueryClientProvider>
        </ThemeProvider>
      </I18nProvider>,
    );
    expect(await screen.findByTestId("settings-idle-sleep-minutes")).toHaveValue(45);
  });

  it("re-fetches persisted toggle and minutes on fresh QueryClient mount (simulated page reload) and surfaces save error", async () => {
    const { client, get, update } = makeClient({ enabled: false, minutes: 90 });
    const first = renderDialog(client, true);
    const toggle = await screen.findByRole("switch", {
      name: /空闲自动休眠|idle auto-sleep/i,
    });
    expect(toggle).toHaveAttribute("aria-checked", "false");
    expect(screen.getByTestId("settings-idle-sleep-minutes")).toHaveValue(90);
    expect(screen.getByTestId("settings-idle-sleep-minutes")).toBeDisabled();
    first.unmount();

    // Fresh mount with brand-new QueryClient re-queries server state cleanly
    const second = renderDialog(client, true);
    expect(await screen.findByTestId("settings-idle-sleep-minutes")).toHaveValue(90);
    expect(get).toHaveBeenCalledTimes(2);

    update.mockRejectedValueOnce(new Error("server unavailable"));
    fireEvent.click(screen.getByRole("switch", { name: /空闲自动休眠|idle auto-sleep/i }));
    expect(await screen.findByTestId("settings-idle-sleep-error")).toHaveTextContent(
      "server unavailable",
    );
    second.unmount();
  });

  it("renders English labels when locale is en", async () => {
    localStorage.setItem("cbrowser.locale", "en");
    const { client } = makeClient({ enabled: true, minutes: 15 });
    renderDialog(client, true);

    expect(
      await screen.findByRole("switch", { name: /idle auto-sleep/i }),
    ).toBeInTheDocument();
    expect(Object.keys(en).sort()).toEqual(Object.keys(zh).sort());
  });
});
