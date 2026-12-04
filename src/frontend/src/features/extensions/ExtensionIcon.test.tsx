import { describe, expect, it, vi } from "vitest";
import "@testing-library/jest-dom/vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ExtensionLibrarySection } from "./ExtensionLibrarySection";
import { ProfileExtensionsSelector } from "../profiles/ProfileExtensionsSelector";
import type { ApiClient } from "../../shared/api/client";
import { ApiClientContext } from "../../shared/api/client_context";
import { I18nProvider } from "../../i18n";
import { ThemeProvider } from "../../theme";

function makeExtClient() {
  const iconAssetId = "a".repeat(64);
  const plainAssetId = "b".repeat(64);
  const items = [
    {
      id: iconAssetId,
      chromium_id: "nngceckbapebfimnlniiiahkandclblb",
      name: "Shield Pro",
      version: "2.4.1",
      manifest_version: 3,
      description: "Tracker guard",
      package_format: "crx3",
      identity_source: "crx3_header",
      manifest_key_sha256: "1".repeat(64),
      archive_sha256: "2".repeat(64),
      has_icon: true,
      icon_url: `/api/v1/extensions/${iconAssetId}/icon`,
      file_count: 5,
      total_bytes: 2048,
      integrity: { ok: true, problems: [] },
      state: "verified",
      used_by_count: 0,
      created_at: "2026-01-01T00:00:00Z",
      updated_at: "2026-01-01T00:00:00Z",
    },
    {
      id: plainAssetId,
      chromium_id: "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee",
      name: "Plain Helper",
      version: "1.0.0",
      manifest_version: 3,
      description: null,
      package_format: "zip",
      identity_source: "manifest_key",
      manifest_key_sha256: "3".repeat(64),
      archive_sha256: "4".repeat(64),
      has_icon: false,
      icon_url: null,
      file_count: 2,
      total_bytes: 512,
      integrity: { ok: true, problems: [] },
      state: "verified",
      used_by_count: 0,
      created_at: "2026-01-01T00:00:00Z",
      updated_at: "2026-01-01T00:00:00Z",
    },
  ];
  return {
    iconAssetId,
    plainAssetId,
    client: {
      extensions: {
        list: vi.fn(async () => ({ items })),
        upload: vi.fn(),
        getUsedBy: vi.fn(async () => ({ asset_id: "", entries: [] })),
        remove: vi.fn(async () => undefined),
      },
    } as unknown as ApiClient,
  };
}

describe("managed extension icon rendering and onError fallback (t123 AC-005)", () => {
  it("renders icon_url img in ExtensionLibrarySection and falls back to puzzle icon on error", async () => {
    const { iconAssetId, plainAssetId, client } = makeExtClient();
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });

    render(
      <I18nProvider>
        <ThemeProvider>
          <QueryClientProvider client={qc}>
            <ApiClientContext.Provider value={client}>
              <MemoryRouter>
                <ExtensionLibrarySection />
              </MemoryRouter>
            </ApiClientContext.Provider>
          </QueryClientProvider>
        </ThemeProvider>
      </I18nProvider>,
    );

    const iconCard = await screen.findByTestId(`extension-card-${iconAssetId}`);
    const plainCard = await screen.findByTestId(`extension-card-${plainAssetId}`);

    const img = iconCard.querySelector("img");
    expect(img).not.toBeNull();
    expect(img).toHaveAttribute("src", `/api/v1/extensions/${iconAssetId}/icon`);
    expect(plainCard.querySelector("img")).toBeNull();
    expect(plainCard.querySelector("svg")).not.toBeNull();

    // Simulate broken icon response -> img unmounts cleanly and fallback puzzle svg renders
    fireEvent.error(img!);
    expect(iconCard.querySelector("img")).toBeNull();
    expect(iconCard.querySelector("svg")).not.toBeNull();
  });

  it("renders icon_url img in ProfileExtensionsSelector (selected & available) and falls back on error", async () => {
    const { iconAssetId, plainAssetId, client } = makeExtClient();
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });

    render(
      <I18nProvider>
        <ThemeProvider>
          <QueryClientProvider client={qc}>
            <ApiClientContext.Provider value={client}>
              <MemoryRouter>
                <ProfileExtensionsSelector
                  extensionIds={[iconAssetId]}
                  onChange={() => {}}
                />
              </MemoryRouter>
            </ApiClientContext.Provider>
          </QueryClientProvider>
        </ThemeProvider>
      </I18nProvider>,
    );

    const selectedRow = await screen.findByTestId(`profile-selected-ext-${iconAssetId}`);
    const availRow = await screen.findByTestId(`profile-available-ext-${plainAssetId}`);

    const selImg = selectedRow.querySelector("img");
    expect(selImg).not.toBeNull();
    expect(selImg).toHaveAttribute("src", `/api/v1/extensions/${iconAssetId}/icon`);
    expect(availRow.querySelector("img")).toBeNull();

    fireEvent.error(selImg!);
    expect(selectedRow.querySelector("img")).toBeNull();
    expect(selectedRow.querySelector("svg")).not.toBeNull();
  });
});
