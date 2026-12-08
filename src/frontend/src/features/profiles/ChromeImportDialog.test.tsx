import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import "@testing-library/jest-dom/vitest";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { I18nProvider, en } from "../../i18n";
import { ThemeProvider } from "../../theme";
import { ApiClientContext } from "../../shared/api/client_context";
import type { ApiClient } from "../../shared/api/client";
import { ChromeImportDialog } from "./ChromeImportDialog";
import { buildChromeImportCommand } from "./chrome_import_command";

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
  if (!HTMLElement.prototype.hasPointerCapture) {
    HTMLElement.prototype.hasPointerCapture = () => false;
  }
  if (!HTMLElement.prototype.setPointerCapture) {
    HTMLElement.prototype.setPointerCapture = () => undefined;
  }
  if (!HTMLElement.prototype.releasePointerCapture) {
    HTMLElement.prototype.releasePointerCapture = () => undefined;
  }
});

function makeStub(issue = vi.fn(async () => ({
  token: "cimp_one_time_secret",
  expires_at: "2026-12-09T06:10:00+08:00",
  scope: "import",
}))) {
  return {
    chromeImport: { issueToken: issue },
    profiles: {
      listCollection: vi.fn(async () => ({
        items: [{ id: "p1", name: "Existing Env" }],
        total: 1,
        page: 1,
        page_size: 100,
      })),
    },
    system: {
      capabilities: vi.fn(async () => ({
        runtime_mode: "container",
        container_mode: true,
        remote_display_supported: true,
        window_activation_supported: false,
        runnable_platforms: ["windows", "macos"],
        ip_protection_level: "container_netns",
        import_port: 56662,
      })),
    },
  } as unknown as ApiClient;
}

function renderDialog(
  stub: ApiClient,
  props: { defaultTargetProfileId?: string; importPort?: number | null } = {},
) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <I18nProvider>
        <ThemeProvider>
          <ApiClientContext.Provider value={stub}>
            <ChromeImportDialog
              open
              onOpenChange={() => undefined}
              importPort={props.importPort ?? 56662}
              defaultTargetProfileId={props.defaultTargetProfileId}
            />
          </ApiClientContext.Provider>
        </ThemeProvider>
      </I18nProvider>
    </QueryClientProvider>,
  );
}

function setSecureContext(value: boolean) {
  Object.defineProperty(window, "isSecureContext", {
    configurable: true,
    value,
  });
}

describe("ChromeImportDialog", () => {
  beforeEach(() => {
    setSecureContext(true);
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: { writeText: vi.fn(async () => undefined) },
    });
  });

  it("issues a token and renders the copyable host command", async () => {
    const stub = makeStub();
    renderDialog(stub);
    fireEvent.click(screen.getByLabelText(en.importDirectEgress));
    fireEvent.click(screen.getByTestId("chrome-import-generate"));

    const command = await screen.findByTestId("chrome-import-command");
    expect(command.textContent).toContain("<<'CBROWSER_CIMP'");
    expect(command.textContent).toContain("cimp_one_time_secret");
    expect(command.textContent).toContain("--import-token-file");
    expect(command.textContent).toContain(
      "http://127.0.0.1:56662/api/v1/import-jobs",
    );
    expect(command.textContent).toContain("--direct-egress-confirmed");
    expect(
      screen.getByText(
        en.importTokenExpiry.replace("{time}", "2026-12-09T06:10:00+08:00"),
      ),
    ).toBeInTheDocument();

    fireEvent.click(screen.getByTestId("chrome-import-copy"));
    await waitFor(() =>
      expect(navigator.clipboard.writeText).toHaveBeenCalledWith(
        command.textContent,
      ),
    );
  });

  it("hides the copy button on an insecure origin but keeps the command readable", async () => {
    setSecureContext(false);
    const stub = makeStub();
    renderDialog(stub);
    fireEvent.click(screen.getByLabelText(en.importDirectEgress));
    fireEvent.click(screen.getByTestId("chrome-import-generate"));

    expect(await screen.findByTestId("chrome-import-command")).toBeInTheDocument();
    expect(screen.queryByTestId("chrome-import-copy")).not.toBeInTheDocument();
    expect(
      screen.getByTestId("chrome-import-copy-unavailable"),
    ).toBeInTheDocument();
  });

  it("targets an existing environment with history, passwords and rebind flags", async () => {
    const stub = makeStub();
    renderDialog(stub, { defaultTargetProfileId: "p1" });

    fireEvent.click(screen.getByLabelText(en.importIncludeHistory));
    fireEvent.click(screen.getByLabelText(en.importIncludePasswords));
    fireEvent.click(screen.getByLabelText(en.importRebind));
    fireEvent.click(screen.getByTestId("chrome-import-generate"));

    const command = await screen.findByTestId("chrome-import-command");
    expect(command.textContent).toContain("--target existing");
    expect(command.textContent).toContain("--profile-id 'p1'");
    expect(command.textContent).toContain("--include-history");
    expect(command.textContent).toContain("--include-passwords");
    expect(command.textContent).toContain("--confirm-passwords");
    expect(command.textContent).toContain("--binding-policy rebind");
  });

  it("requires the direct egress confirmation before issuing a token", () => {
    const stub = makeStub();
    renderDialog(stub);
    expect(screen.getByTestId("chrome-import-generate")).toBeDisabled();
    fireEvent.click(screen.getByLabelText(en.importDirectEgress));
    expect(screen.getByTestId("chrome-import-generate")).toBeEnabled();
  });

  it("surfaces token issue failures without leaving a stale command", async () => {
    const stub = makeStub(vi.fn(async () => {
      throw new Error("denied");
    }));
    renderDialog(stub);
    fireEvent.click(screen.getByLabelText(en.importDirectEgress));
    fireEvent.click(screen.getByTestId("chrome-import-generate"));
    expect(await screen.findByTestId("chrome-import-error")).toHaveTextContent(
      en.importIssueFailed.replace("{error}", "denied"),
    );
    expect(screen.queryByTestId("chrome-import-command")).not.toBeInTheDocument();
  });

  it("drops the rebind flag when switching back to a new environment", async () => {
    const stub = makeStub();
    renderDialog(stub);

    fireEvent.click(screen.getByLabelText(en.importTargetMode));
    fireEvent.click(
      await screen.findByRole("option", { name: en.importTargetExisting }),
    );
    fireEvent.click(screen.getByLabelText(en.importRebind));

    fireEvent.click(screen.getByLabelText(en.importTargetMode));
    fireEvent.click(
      await screen.findByRole("option", { name: en.importTargetNew }),
    );
    fireEvent.click(screen.getByLabelText(en.importDirectEgress));
    fireEvent.click(screen.getByTestId("chrome-import-generate"));

    const command = await screen.findByTestId("chrome-import-command");
    expect(command.textContent).toContain("--target new");
    expect(command.textContent).not.toContain("--binding-policy");
  });

  it("shows egress and fingerprint risk warnings before token issuance", () => {
    const stub = makeStub();
    renderDialog(stub);
    const risk = screen.getByTestId("chrome-import-risk");
    expect(risk).toHaveTextContent(en.importRiskEgress);
    expect(risk).toHaveTextContent(en.importRiskFingerprint);
  });

});

describe("buildChromeImportCommand", () => {
  it("omits the import URL when the runtime exposes no import port", () => {
    const command = buildChromeImportCommand({
      token: "cimp_x",
      chromeProfile: "Default",
      targetMode: "new",
      newName: "Env",
      includeHistory: false,
      includePasswords: false,
      rebind: false,
      importPort: null,
    });
    expect(command).not.toContain("--import-url");
    expect(command.endsWith("--import-token-file \"$HOME/.config/cbrowser/import_token\"")).toBe(
      true,
    );
  });

  it("quotes profile names with single quotes", () => {
    const command = buildChromeImportCommand({
      token: "cimp_x",
      chromeProfile: "O'Brien",
      targetMode: "new",
      newName: "Env",
      includeHistory: false,
      includePasswords: false,
      rebind: false,
      importPort: 56662,
    });
    expect(command).toContain("--profile 'O'\\''Brien'");
  });
});
