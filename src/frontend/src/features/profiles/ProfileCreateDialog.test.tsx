import { beforeAll, describe, expect, it, vi } from "vitest";
import "@testing-library/jest-dom/vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { I18nProvider, en } from "../../i18n";
import { ThemeProvider } from "../../theme";
import { ToastProvider } from "../../shared/ui";
import { ApiClientContext } from "../../shared/api/client_context";
import type { ApiClient } from "../../shared/api/client";
import type {
  ProfileCreateRequest,
  ProfileResponse,
  ProfileRuntimeResponse,
} from "../../shared/api/types";
import { ProfileCreateDialog } from "./ProfileCreateDialog";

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
        static fromRect() {
          return new DOMRect();
        }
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

function profile(): ProfileResponse {
  return {
    id: "p1",
    name: "Original",
    display_number: 1,
    fingerprint_seed: 101,
    group_id: null,
    proxy_id: null,
    timezone: null,
    locale: null,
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
    user_data_dir: "/data/p1",
    sort_order: 0,
    current_config_version: 1,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
  };
}

function runtime(): ProfileRuntimeResponse {
  return {
    profile_id: "p-new",
    display_number: 1,
    desired_state: "running",
    observed_state: "running",
    runtime_instance_id: "inst_1",
    config_version: 1,
    config_pending: false,
    state_revision: 1,
    failure_count: 0,
    restart_blocked: false,
    last_exit_event_id: null,
    updated_at: "2026-01-01T00:00:00Z",
  };
}

function makeStub() {
  return {
    profiles: {
      create: vi.fn(async (data: ProfileCreateRequest) => ({
        ...profile(),
        id: "p-new",
        ...data,
      })),
      setDesiredState: vi.fn(async () => runtime()),
      list: vi.fn(async () => [profile()]),
      get: vi.fn(async () => profile()),
      getRuntime: vi.fn(async () => runtime()),
      update: vi.fn(async () => profile()),
      stop: vi.fn(async () => runtime()),
      retrySearchDefaults: vi.fn(async () => runtime()),
      delete: vi.fn(async () => undefined),
      duplicate: vi.fn(async () => profile()),
      reset: vi.fn(async () => profile()),
    },
    groups: {
      list: vi.fn(async () => []),
      create: vi.fn(async () => ({
        id: "g1",
        name: "Work",
        color: "slate",
        sort_order: 0,
        created_at: "2026-01-01T00:00:00Z",
        updated_at: "2026-01-01T00:00:00Z",
      })),
    },
    proxies: { list: vi.fn(async () => []) },
    fontSets: { list: vi.fn(async () => ({ items: [], default_font_set_id: { windows: null, macos: null } })) },
    extensions: { list: vi.fn(async () => ({ items: [] })) },
  } as unknown as ApiClient & {
    profiles: {
      create: ReturnType<typeof vi.fn>;
      setDesiredState: ReturnType<typeof vi.fn>;
    };
  };
}

function renderDialog(
  stub: ReturnType<typeof makeStub>,
  onOpenChange: (open: boolean) => void,
) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <I18nProvider>
        <ThemeProvider>
          <ToastProvider>
            <ApiClientContext.Provider value={stub}>
              <MemoryRouter>
                <ProfileCreateDialog open onOpenChange={onOpenChange} />
              </MemoryRouter>
            </ApiClientContext.Provider>
          </ToastProvider>
        </ThemeProvider>
      </I18nProvider>
    </QueryClientProvider>,
  );
}

describe("ProfileCreateDialog", () => {
  // t073 AC-006: 新建弹窗升级为 size="lg" 宽容器，幂等状态机保持原样。
  it("uses the wide lg dialog container", async () => {
    const stub = makeStub();
    const onOpenChange = vi.fn();
    renderDialog(stub, onOpenChange);

    const dialog = await screen.findByRole("dialog");
    expect(dialog.className).toContain("max-w-dialog-lg");
    expect(dialog.className).toContain("max-h-dialog-height");
    expect(await screen.findByTestId("env-new-dialog")).toBeInTheDocument();
  });

  it("creates a profile from the form", async () => {
    const stub = makeStub();
    const onOpenChange = vi.fn();
    renderDialog(stub, onOpenChange);

    await screen.findByTestId("env-new-dialog");
    fireEvent.change(screen.getByTestId("profile-form-name"), {
      target: { value: "New env" },
    });
    fireEvent.click(screen.getByTestId("profile-form-submit"));

    await waitFor(() => expect(stub.profiles.create).toHaveBeenCalledTimes(1));
    expect(stub.profiles.create).toHaveBeenCalledWith(
      expect.objectContaining({ name: "New env" }),
      expect.any(String),
    );
    expect(stub.profiles.setDesiredState).not.toHaveBeenCalled();
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
  });

  it("starts the profile after create-and-start", async () => {
    const stub = makeStub();
    const onOpenChange = vi.fn();
    renderDialog(stub, onOpenChange);

    await screen.findByTestId("env-new-dialog");
    fireEvent.change(screen.getByTestId("profile-form-name"), {
      target: { value: "Started env" },
    });
    fireEvent.click(screen.getByTestId("profile-form-submit-start"));

    await waitFor(() =>
      expect(stub.profiles.setDesiredState).toHaveBeenCalledTimes(1),
    );
    expect(stub.profiles.setDesiredState).toHaveBeenCalledWith(
      "p-new",
      "running",
      expect.any(String),
    );
    const createOrder = stub.profiles.create.mock.invocationCallOrder[0] as number;
    const startOrder = stub.profiles.setDesiredState.mock
      .invocationCallOrder[0] as number;
    expect(createOrder).toBeLessThan(startOrder);
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
  });

  it("blocks submission when the name is empty and shows a field error", async () => {
    const stub = makeStub();
    const onOpenChange = vi.fn();
    renderDialog(stub, onOpenChange);

    await screen.findByTestId("env-new-dialog");
    const dialog = screen.getByTestId("env-new-dialog");
    fireEvent.click(within(dialog).getByTestId("profile-form-submit"));

    expect(await within(dialog).findByTestId("profile-form-error")).toBeInTheDocument();
    expect(within(dialog).getByTestId("profile-form-name-error")).toHaveTextContent(
      en.formNameRequired,
    );
    expect(stub.profiles.create).not.toHaveBeenCalled();
    expect(onOpenChange).not.toHaveBeenCalledWith(false);
  });

  it("create success + start failure switches to retry/close without duplicate create", async () => {
    const stub = makeStub();
    stub.profiles.setDesiredState.mockRejectedValueOnce(new Error("start boom"));
    const onOpenChange = vi.fn();
    renderDialog(stub, onOpenChange);

    await screen.findByTestId("env-new-dialog");
    fireEvent.change(screen.getByTestId("profile-form-name"), {
      target: { value: "Retry env" },
    });
    fireEvent.click(screen.getByTestId("profile-form-submit-start"));

    const error = await screen.findByTestId("env-new-error");
    expect(error).toHaveTextContent("p-new");
    expect(error).toHaveTextContent("start boom");
    // P1-F: 错误文案走 i18n（en 模板断言）。
    expect(error).toHaveTextContent(
      en.profileCreateStartFailed
        .replace("{id}", "p-new")
        .replace("{error}", "start boom"),
    );
    expect(await screen.findByTestId("env-new-retry-start")).toHaveTextContent(
      en.profileCreateRetryStart,
    );
    expect(screen.getByTestId("env-new-close")).toBeInTheDocument();
    expect(onOpenChange).not.toHaveBeenCalledWith(false);
    expect(stub.profiles.create).toHaveBeenCalledTimes(1);

    // 重试只调 start，不再重复 create（同名 409 消失）。
    stub.profiles.setDesiredState.mockResolvedValueOnce(runtime());
    fireEvent.click(screen.getByTestId("env-new-retry-start"));
    await waitFor(() =>
      expect(stub.profiles.setDesiredState).toHaveBeenCalledTimes(2),
    );
    expect(stub.profiles.create).toHaveBeenCalledTimes(1);
    expect(stub.profiles.setDesiredState).toHaveBeenNthCalledWith(
      2,
      "p-new",
      "running",
      expect.any(String),
    );
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
  });

  it("retry start failure keeps the dialog open for another retry", async () => {
    const stub = makeStub();
    stub.profiles.setDesiredState.mockRejectedValue(new Error("still down"));
    const onOpenChange = vi.fn();
    renderDialog(stub, onOpenChange);

    await screen.findByTestId("env-new-dialog");
    fireEvent.change(screen.getByTestId("profile-form-name"), {
      target: { value: "Flaky env" },
    });
    fireEvent.click(screen.getByTestId("profile-form-submit-start"));
    await screen.findByTestId("env-new-retry-start");
    expect(stub.profiles.create).toHaveBeenCalledTimes(1);

    fireEvent.click(screen.getByTestId("env-new-retry-start"));
    await waitFor(() =>
      expect(stub.profiles.setDesiredState).toHaveBeenCalledTimes(2),
    );
    expect(await screen.findByTestId("env-new-retry-start")).toBeInTheDocument();
    expect(stub.profiles.create).toHaveBeenCalledTimes(1);
    expect(onOpenChange).not.toHaveBeenCalledWith(false);
  });

  it("close/reopen during a pending create reuses the same key (t056 A23)", async () => {
    // The create is in flight when the dialog closes; the first attempt
    // then fails, and the reopened dialog resubmits with the SAME
    // idempotency key, so the backend returns the first result instead
    // of creating a second Profile.  One dialog instance stays mounted
    // throughout (only its open state toggles), so its key ref survives.
    const { useState } = await import("react");
    const stub = makeStub();
    let rejectCreate!: (err: unknown) => void;
    const pending = new Promise<ProfileResponse>((_resolve, reject) => {
      rejectCreate = reject;
    });
    stub.profiles.create.mockImplementationOnce(() => pending);
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });
    function Harness() {
      const [open, setOpen] = useState(true);
      return (
        <QueryClientProvider client={queryClient}>
          <I18nProvider>
            <ThemeProvider>
              <ToastProvider>
                <ApiClientContext.Provider value={stub}>
                  <MemoryRouter>
                    <button data-testid="harness-close" onClick={() => setOpen(false)}>
                      close
                    </button>
                    <button data-testid="harness-open" onClick={() => setOpen(true)}>
                      open
                    </button>
                    <ProfileCreateDialog open={open} onOpenChange={setOpen} />
                  </MemoryRouter>
                </ApiClientContext.Provider>
              </ToastProvider>
            </ThemeProvider>
          </I18nProvider>
        </QueryClientProvider>
      );
    }
    render(<Harness />);
    await screen.findByTestId("env-new-dialog");
    fireEvent.change(screen.getByTestId("profile-form-name"), {
      target: { value: "Draft env" },
    });
    fireEvent.click(screen.getByTestId("profile-form-submit"));
    await waitFor(() =>
      expect(stub.profiles.create).toHaveBeenCalledTimes(1),
    );
    const firstKey = stub.profiles.create.mock.calls[0]![1] as string;
    expect(firstKey).not.toBe("");

    fireEvent.click(screen.getByTestId("harness-close"));
    rejectCreate(new Error("network down"));
    await waitFor(() =>
      expect(screen.queryByTestId("env-new-dialog")).toBeNull(),
    );
    fireEvent.click(screen.getByTestId("harness-open"));
    await screen.findByTestId("env-new-dialog");
    fireEvent.change(screen.getByTestId("profile-form-name"), {
      target: { value: "Draft env" },
    });
    fireEvent.click(screen.getByTestId("profile-form-submit"));
    await waitFor(() =>
      expect(stub.profiles.create).toHaveBeenCalledTimes(2),
    );
    expect(stub.profiles.create.mock.calls[1]![1]).toBe(firstKey);
  });

  it("a double submit in one tick creates only once (t056 A23)", async () => {
    const stub = makeStub();
    const onOpenChange = vi.fn();
    renderDialog(stub, onOpenChange);

    await screen.findByTestId("env-new-dialog");
    fireEvent.change(screen.getByTestId("profile-form-name"), {
      target: { value: "Double env" },
    });
    // Two submits before React re-renders with isPending: the synchronous
    // ref lock, not the (async) disabled state, must dedupe them.
    fireEvent.click(screen.getByTestId("profile-form-submit"));
    fireEvent.click(screen.getByTestId("profile-form-submit"));
    await waitFor(() =>
      expect(stub.profiles.create).toHaveBeenCalledTimes(1),
    );
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
    expect(stub.profiles.create).toHaveBeenCalledTimes(1);
  });

  it("submits disable_idle_sleep=true from the advanced section when creating a new environment (t119 AC-004)", async () => {
    const stub = makeStub();
    const onOpenChange = vi.fn();
    renderDialog(stub, onOpenChange);

    const dialog = await screen.findByTestId("env-new-dialog");
    fireEvent.change(within(dialog).getByTestId("profile-form-name"), {
      target: { value: "Exempt New Env" },
    });
    const checkbox = within(within(dialog).getByTestId("profile-form-advanced")).getByRole(
      "checkbox",
      { name: /never auto-sleep|不要自动休眠/i },
    );
    expect(checkbox).not.toBeChecked();
    fireEvent.click(checkbox);
    fireEvent.click(within(dialog).getByTestId("profile-form-submit"));

    await waitFor(() => expect(stub.profiles.create).toHaveBeenCalledTimes(1));
    const submitted = stub.profiles.create.mock.calls[0]?.[0] as Record<string, unknown>;
    expect(submitted.disable_idle_sleep).toBe(true);
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
  });
});
