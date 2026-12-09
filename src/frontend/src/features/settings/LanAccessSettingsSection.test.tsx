import { describe, expect, it, vi } from "vitest";
import "@testing-library/jest-dom/vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { LanAccessSettingsSection } from "./LanAccessSettingsSection";
import type { ApiClient } from "../../shared/api/client";
import { ApiClientContext } from "../../shared/api/client_context";
import { I18nProvider, en } from "../../i18n";
import { ThemeProvider } from "../../theme";

function makeClient(initial: boolean | undefined) {
  let state: Record<string, unknown> = {
    theme: "dark",
    locale: "en",
    idle_sleep_enabled: true,
    idle_sleep_minutes: 15,
    ...(initial === undefined ? {} : { allow_lan_access: initial }),
  };
  const get = vi.fn(async () => ({ ...state }));
  const update = vi.fn(async (patch: Record<string, unknown>) => {
    state = { ...state, ...patch };
    return { ...state };
  });
  const client = {
    settings: { get, update },
  } as unknown as ApiClient;
  return { client, update };
}

function renderSection(client: ApiClient) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <I18nProvider>
      <ThemeProvider>
        <QueryClientProvider client={queryClient}>
          <ApiClientContext.Provider value={client}>
            <LanAccessSettingsSection />
          </ApiClientContext.Provider>
        </QueryClientProvider>
      </ThemeProvider>
    </I18nProvider>,
  );
}

describe("LAN access setting (desktop)", () => {
  it("defaults on when the stored setting is absent and saves toggles", async () => {
    const { client, update } = makeClient(undefined);
    renderSection(client);

    const toggle = await screen.findByRole("switch", { name: en.lanAccessToggleLabel });
    expect(toggle).toHaveAttribute("aria-checked", "true");

    fireEvent.click(toggle);
    await waitFor(() => expect(update).toHaveBeenCalledWith({ allow_lan_access: false }));
  });

  it("reflects a stored disabled value", async () => {
    const { client } = makeClient(false);
    renderSection(client);

    const toggle = await screen.findByRole("switch", { name: en.lanAccessToggleLabel });
    expect(toggle).toHaveAttribute("aria-checked", "false");
  });
});
