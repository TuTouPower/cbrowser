import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import "@testing-library/jest-dom/vitest";
import { MemoryRouter } from "react-router";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { SettingsDialog } from "./SettingsDialog";
import { ProfileForm } from "../profiles/ProfileForm";
import { I18nProvider } from "../../i18n";
import { ThemeProvider } from "../../theme";
import { ApiClientContext } from "../../shared/api/client_context";
import type { ApiClient } from "../../shared/api/client";

vi.mock("../auth/useAuth", () => ({
  useAuth: () => ({ logout: vi.fn(async () => undefined) }),
}));

interface FontSetFixture {
  platform: string;
  set_id: string;
  source?: string | null;
  source_version?: string | null;
  integrity: { ok: boolean; problems?: string[] };
  file_count: number;
  used_by_count: number;
}

function makeClient(options: {
  fontSetsReject?: boolean;
  fontSets?: FontSetFixture[];
  extensions?: Record<string, unknown>[];
  removeFn?: ReturnType<typeof vi.fn>;
  uploadFn?: ReturnType<typeof vi.fn>;
  usedByFn?: ReturnType<typeof vi.fn>;
} = {}) {
  const fontSetsList = vi.fn(async () => {
    if (options.fontSetsReject) throw new Error("font sets unavailable");
    return {
      items: options.fontSets ?? [],
      default_font_set_id: { windows: null, macos: null },
    };
  });
  const healthCheck = vi.fn(async () => undefined);
  const client = {
    request: vi.fn(async () => ({})),
    profiles: { create: vi.fn(async () => ({ id: "p-new" })) },
    groups: { list: vi.fn(async () => []), create: vi.fn(async () => ({})) },
    proxies: { list: vi.fn(async () => []) },
    fontSets: { list: fontSetsList },
    extensions: {
      list: vi.fn(async () => ({ items: options.extensions ?? [] })),
      upload: options.uploadFn ?? vi.fn(),
      getUsedBy: options.usedByFn ?? vi.fn(async () => ({ asset_id: "", entries: [] })),
      remove: options.removeFn ?? vi.fn(async () => undefined),
    },
    settings: {
      get: vi.fn(async () => ({
        theme: "dark" as const,
        locale: "zh" as const,
        idle_sleep_enabled: true,
        idle_sleep_minutes: 15,
      })),
      update: vi.fn(async () => ({
        theme: "dark" as const,
        locale: "zh" as const,
        idle_sleep_enabled: true,
        idle_sleep_minutes: 15,
      })),
    },
    health: { check: healthCheck },
  } as unknown as ApiClient;
  return { client, fontSetsList, healthCheck };
}

function renderDialog(client: ApiClient, withProfileForm = false) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <I18nProvider>
      <ThemeProvider>
        <QueryClientProvider client={queryClient}>
          <ApiClientContext.Provider value={client}>
            <MemoryRouter>
              <SettingsDialog open={true} onOpenChange={() => undefined} />
              {withProfileForm ? (
                <ProfileForm mode="create" onSubmit={async () => {}} />
              ) : null}
            </MemoryRouter>
          </ApiClientContext.Provider>
        </QueryClientProvider>
      </ThemeProvider>
    </I18nProvider>,
  );
}

describe("A21 SettingsDialog uses generated contract and unified query client", () => {
  beforeEach(() => {
    localStorage.clear();
    localStorage.setItem("cbrowser.locale", "en");
  });

  afterEach(() => {
    vi.restoreAllMocks();
    localStorage.clear();
  });

  it("renders the shared font query error state", async () => {
    const { client, fontSetsList } = makeClient({ fontSetsReject: true });
    renderDialog(client);
    await waitFor(() =>
      expect(screen.getByTestId("font-sets-error")).toBeInTheDocument(),
    );
    expect(fontSetsList).toHaveBeenCalled();
  });

  it("switches i18n labels in SettingsDialog and ProfileForm", async () => {
    localStorage.setItem("cbrowser.locale", "zh");
    const { client } = makeClient();
    renderDialog(client, true);

    expect(await screen.findByText("控制 API")).toBeInTheDocument();
    expect(screen.getByText("环境名称")).toBeInTheDocument();
    expect(screen.getByLabelText("宽度 (px)")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByText("正常")).toBeInTheDocument());

    fireEvent.click(screen.getByRole("button", { name: "English" }));

    expect(screen.getByText("Control API")).toBeInTheDocument();
    expect(screen.getByText("Name")).toBeInTheDocument();
    expect(screen.getByLabelText("Width (px)")).toBeInTheDocument();
  });

  it("renders font set metadata and integrity warnings inside SettingsDialog", async () => {
    const { client } = makeClient({
      fontSets: [
        {
          platform: "windows",
          set_id: "win11",
          source: "Windows 11 Enterprise",
          source_version: "10.0.22631",
          integrity: { ok: true },
          file_count: 346,
          used_by_count: 2,
        },
        {
          platform: "macos",
          set_id: "pingfang",
          source: "macOS",
          source_version: "14",
          integrity: { ok: false, problems: ["missing: PingFang.ttc"] },
          file_count: 5,
          used_by_count: 0,
        },
      ],
    });
    renderDialog(client);

    const winCard = await screen.findByTestId("font-set-windows-win11");
    expect(winCard).toHaveTextContent("Windows Standard Font Pack");
    expect(winCard).toHaveTextContent("346");
    expect(winCard).toHaveTextContent("2");

    const macCard = screen.getByTestId("font-set-macos-pingfang");
    expect(macCard).toHaveTextContent("macOS PingFang Font Pack");
    expect(screen.getByTestId("font-set-integrity-bad")).toBeInTheDocument();
    expect(screen.getByTestId("font-set-problems")).toHaveTextContent(
      "missing: PingFang.ttc",
    );
  });

  it("renders read-only network access info with zero legacy LAN controls", async () => {
    const { client, healthCheck, fontSetsList } = makeClient();
    renderDialog(client);

    expect(await screen.findByText("Network Access")).toBeInTheDocument();
    expect(screen.getByTestId("network-current-address")).toHaveTextContent(
      window.location.origin,
    );
    expect(screen.getByTestId("network-current-port")).toHaveTextContent(
      window.location.port || "443",
    );
    expect(screen.getByText(/fixed at deploy time/i)).toBeInTheDocument();

    for (const testId of [
      "lan-access-toggle",
      "lan-ip-input",
      "https-port-input",
      "save-network-btn",
      "apply-network-btn",
      "download-root-ca-btn",
      "apply-modal",
      "admin-password-input",
    ]) {
      expect(screen.queryByTestId(testId)).not.toBeInTheDocument();
    }

    await waitFor(() => expect(healthCheck).toHaveBeenCalled());
    expect(fontSetsList).toHaveBeenCalled();
  });

  it("renders managed extensions library in SettingsDialog with delete and upload handling", async () => {
    const usedId = "1".repeat(64);
    const freeId = "2".repeat(64);
    const removeFn = vi.fn(async () => undefined);
    const uploadFn = vi.fn(async () => {
      throw new Error("indeterminate_extension_identity");
    });
    const usedByFn = vi.fn(async () => ({
      asset_id: usedId,
      entries: [
        {
          profile_id: "p1",
          profile_name: "Vault Profile",
          display_number: 4,
          kind: "bound",
          observed_state: "running",
        },
      ],
    }));

    const { client } = makeClient({
      extensions: [
        {
          id: usedId,
          chromium_id: "nngceckbapebfimnlniiiahkandclblb",
          name: "Bitwarden",
          version: "2026.11.0",
          manifest_version: 3,
          description: "Password manager",
          package_format: "crx3",
          identity_source: "crx3_header",
          manifest_key_sha256: "a".repeat(64),
          archive_sha256: "b".repeat(64),
          has_icon: false,
          icon_url: null,
          file_count: 10,
          total_bytes: 4096,
          integrity: { ok: true, problems: [] },
          state: "verified",
          used_by_count: 1,
          created_at: "2026-01-01T00:00:00Z",
          updated_at: "2026-01-01T00:00:00Z",
        },
        {
          id: freeId,
          chromium_id: "eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee",
          name: "Unused Helper",
          version: "0.1.0",
          manifest_version: 3,
          description: null,
          package_format: "zip",
          identity_source: "manifest_key",
          manifest_key_sha256: "c".repeat(64),
          archive_sha256: "d".repeat(64),
          has_icon: false,
          icon_url: null,
          file_count: 2,
          total_bytes: 256,
          integrity: { ok: true, problems: [] },
          state: "verified",
          used_by_count: 0,
          created_at: "2026-01-01T00:00:00Z",
          updated_at: "2026-01-01T00:00:00Z",
        },
      ],
      removeFn,
      uploadFn,
      usedByFn,
    });
    renderDialog(client);

    const usedCard = await screen.findByTestId(`extension-card-${usedId}`);
    expect(usedCard).toHaveTextContent("Bitwarden");
    expect(usedCard).toHaveTextContent("nngceckbapebfimnlniiiahkandclblb");
    expect(screen.getByTestId(`extension-delete-btn-${usedId}`)).toBeDisabled();
    expect(screen.getByTestId(`extension-delete-btn-${freeId}`)).not.toBeDisabled();

    fireEvent.click(screen.getByTestId(`extension-used-by-btn-${usedId}`));
    const usedByList = await screen.findByTestId(`extension-used-by-${usedId}`);
    expect(usedByList).toHaveTextContent("Vault Profile");
    expect(usedByList.textContent).not.toContain("#4");

    fireEvent.click(screen.getByTestId(`extension-delete-btn-${freeId}`));
    await waitFor(() => expect(removeFn).toHaveBeenCalledWith(freeId));

    const badZip = new File([new Uint8Array([9, 9])], "bad.zip");
    fireEvent.change(screen.getByTestId("extensions-file-input"), {
      target: { files: [badZip] },
    });
    expect(await screen.findByTestId("extensions-action-error")).toHaveTextContent(
      "indeterminate_extension_identity",
    );
  });
});
