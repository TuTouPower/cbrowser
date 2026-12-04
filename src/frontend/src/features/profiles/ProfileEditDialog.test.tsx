import { beforeAll, describe, expect, it, vi } from "vitest";
import "@testing-library/jest-dom/vitest";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { I18nProvider } from "../../i18n";
import { ThemeProvider } from "../../theme";
import { ToastProvider } from "../../shared/ui";
import { ApiClientContext } from "../../shared/api/client_context";
import type { ApiClient } from "../../shared/api/client";
import type { ProfileResponse } from "../../shared/api/types";
import { ProfileEditDialog } from "./ProfileEditDialog";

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

function makeStub(updateImpl?: (id: string, data: unknown) => Promise<ProfileResponse>) {
  return {
    profiles: {
      update: vi.fn(
        updateImpl ?? (async () => profile()),
      ),
      list: vi.fn(async () => [profile()]),
      get: vi.fn(async () => profile()),
      getRuntime: vi.fn(async () => null),
    },
    groups: { list: vi.fn(async () => []) },
    proxies: { list: vi.fn(async () => []) },
    fontSets: {
      list: vi.fn(async () => ({
        items: [],
        default_font_set_id: { windows: null, macos: null },
      })),
    },
    extensions: {
      list: vi.fn(async () => ({ items: [] })),
    },
  } as unknown as ApiClient & {
    profiles: { update: ReturnType<typeof vi.fn> };
  };
}

function renderDialog(
  stub: ReturnType<typeof makeStub>,
  onOpenChange: (open: boolean) => void,
) {
  const queryClient = new QueryClient({
    defaultOptions: {
      queries: { retry: false },
      mutations: { retry: false },
    },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <I18nProvider>
        <ThemeProvider>
          <ToastProvider>
            <ApiClientContext.Provider value={stub}>
              <MemoryRouter>
                <ProfileEditDialog
                  open
                  profile={profile()}
                  onOpenChange={onOpenChange}
                />
              </MemoryRouter>
            </ApiClientContext.Provider>
          </ToastProvider>
        </ThemeProvider>
      </I18nProvider>
    </QueryClientProvider>,
  );
}

// t073 AC-006: 宽编辑弹窗、差分更新、失败不关窗。
describe("ProfileEditDialog", () => {
  it("uses the wide lg dialog container", async () => {
    renderDialog(makeStub(), vi.fn());
    const dialog = await screen.findByRole("dialog");
    expect(dialog.className).toContain("max-w-dialog-lg");
    expect(dialog.className).toContain("max-h-dialog-height");
    expect(screen.getByTestId("env-edit-dialog")).toBeInTheDocument();
  });

  it("submits only changed fields and closes on success", async () => {
    const stub = makeStub();
    const onOpenChange = vi.fn();
    renderDialog(stub, onOpenChange);

    const dialog = await screen.findByTestId("env-edit-dialog");
    fireEvent.change(within(dialog).getByTestId("profile-form-name"), {
      target: { value: "Renamed" },
    });
    fireEvent.click(within(dialog).getByTestId("profile-form-submit"));

    await waitFor(() => expect(stub.profiles.update).toHaveBeenCalledTimes(1));
    const [id, data] = stub.profiles.update.mock.calls[0] as [
      string,
      Record<string, unknown>,
      string,
    ];
    expect(id).toBe("p1");
    expect(data).toEqual({ name: "Renamed" });
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
  });

  it("keeps the dialog open and shows an error when update fails", async () => {
    const stub = makeStub(async () => {
      throw new Error("boom");
    });
    const onOpenChange = vi.fn();
    renderDialog(stub, onOpenChange);

    const dialog = await screen.findByTestId("env-edit-dialog");
    fireEvent.change(within(dialog).getByTestId("profile-form-name"), {
      target: { value: "Renamed" },
    });
    fireEvent.click(within(dialog).getByTestId("profile-form-submit"));

    expect(await screen.findByTestId("env-edit-error")).toBeInTheDocument();
    expect(onOpenChange).not.toHaveBeenCalledWith(false);

    // t073_gen_f001: 关闭回调必须重置 saveError，避免关闭后重开残留旧错误横幅。
    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() =>
      expect(screen.queryByTestId("env-edit-error")).toBeNull(),
    );
  });

  it("submits only disable_idle_sleep on toggle and echoes saved state when reopened (t119 AC-004)", async () => {
    const saved = { ...profile(), disable_idle_sleep: true };
    const stub = makeStub(async () => saved);
    const onOpenChange = vi.fn();
    const view = renderDialog(stub, onOpenChange);

    const dialog = await screen.findByTestId("env-edit-dialog");
    const checkbox = within(within(dialog).getByTestId("profile-form-advanced")).getByRole(
      "checkbox",
      { name: /never auto-sleep|不要自动休眠/i },
    );
    expect(checkbox).not.toBeChecked();
    fireEvent.click(checkbox);
    fireEvent.click(within(dialog).getByTestId("profile-form-submit"));

    await waitFor(() => expect(stub.profiles.update).toHaveBeenCalledTimes(1));
    expect(stub.profiles.update.mock.calls[0]?.[1]).toEqual({ disable_idle_sleep: true });
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));

    // Close and reopen dialog with updated profile and verify checked state echoes
    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
    });
    view.rerender(
      <QueryClientProvider client={queryClient}>
        <I18nProvider>
          <ThemeProvider>
            <ToastProvider>
              <ApiClientContext.Provider value={stub}>
                <MemoryRouter>
                  <ProfileEditDialog
                    open={false}
                    profile={saved}
                    onOpenChange={onOpenChange}
                  />
                </MemoryRouter>
              </ApiClientContext.Provider>
            </ToastProvider>
          </ThemeProvider>
        </I18nProvider>
      </QueryClientProvider>,
    );
    await waitFor(() =>
      expect(screen.queryByTestId("env-edit-dialog")).toBeNull(),
    );

    view.rerender(
      <QueryClientProvider client={queryClient}>
        <I18nProvider>
          <ThemeProvider>
            <ToastProvider>
              <ApiClientContext.Provider value={stub}>
                <MemoryRouter>
                  <ProfileEditDialog
                    open={true}
                    profile={saved}
                    onOpenChange={onOpenChange}
                  />
                </MemoryRouter>
              </ApiClientContext.Provider>
            </ToastProvider>
          </ThemeProvider>
        </I18nProvider>
      </QueryClientProvider>,
    );
    const reopened = await screen.findByTestId("env-edit-dialog");
    expect(
      within(within(reopened).getByTestId("profile-form-advanced")).getByRole(
        "checkbox",
        { name: /never auto-sleep|不要自动休眠/i },
      ),
    ).toBeChecked();
  });
});


describe("ProfileEditDialog dual Save vs Save & Restart actions (t124 AC-004/AC-005)", () => {
  function makeLifecycleStub(opts: {
    observedState?: "stopped" | "starting" | "running" | "stopping" | "error";
    configPending?: boolean;
    failUpdate?: boolean;
    failStopOnce?: boolean;
  } = {}) {
    const callOrder: string[] = [];
    let currentState = opts.observedState ?? "running";
    let currentDesired: "running" | "stopped" =
      currentState === "running" || currentState === "starting" ? "running" : "stopped";
    let currentPending = opts.configPending ?? false;
    let instanceId = "inst-1";
    let configVersion = 1;
    let stopFailedOnce = false;

    const buildRuntime = () => ({
      profile_id: "p1",
      display_number: 1,
      desired_state: currentDesired,
      observed_state: currentState,
      runtime_instance_id: currentState === "stopped" ? null : instanceId,
      config_version: configVersion,
      config_pending: currentPending,
      state_revision: configVersion,
      failure_count: 0,
      restart_blocked: false,
      last_exit_event_id: null,
      last_started_at: "2026-01-01T00:00:00Z",
      last_stopped_at: null,
      preview_captured_at: null,
      last_coordinator_error: null,
      updated_at: "2026-01-01T00:00:00Z",
    });

    const stub = {
      callOrder,
      profiles: {
        update: vi.fn(async (_id: string, data: Record<string, unknown>) => {
          callOrder.push("patch");
          if (opts.failUpdate) {
            throw new Error("patch rejected");
          }
          configVersion += 1;
          currentPending = currentState === "running" || currentState === "starting";
          return {
            ...profile(),
            ...data,
            current_config_version: configVersion,
            updated_at: `2026-01-01T00:00:0${configVersion}Z`,
          };
        }),
        list: vi.fn(async () => [profile()]),
        get: vi.fn(async () => profile()),
        getRuntime: vi.fn(async () => buildRuntime()),
        stop: vi.fn(async () => {
          callOrder.push("stop");
          if (opts.failStopOnce && !stopFailedOnce) {
            stopFailedOnce = true;
            throw new Error("stop failed");
          }
          currentDesired = "stopped";
          currentState = "stopped";
          return buildRuntime();
        }),
        setDesiredState: vi.fn(async (_id: string, state: "running" | "stopped") => {
          callOrder.push(`start:${state}`);
          currentDesired = state;
          currentState = state;
          if (state === "running") {
            instanceId = "inst-2";
            currentPending = false;
          }
          return buildRuntime();
        }),
      },
      groups: { list: vi.fn(async () => []) },
      proxies: { list: vi.fn(async () => []) },
      fontSets: {
        list: vi.fn(async () => ({
          items: [],
          default_font_set_id: { windows: null, macos: null },
        })),
      },
      extensions: {
        list: vi.fn(async () => ({ items: [] })),
      },
    };
    return stub as unknown as ReturnType<typeof makeStub> & {
      callOrder: string[];
      profiles: {
        update: ReturnType<typeof vi.fn>;
        getRuntime: ReturnType<typeof vi.fn>;
        stop: ReturnType<typeof vi.fn>;
        setDesiredState: ReturnType<typeof vi.fn>;
      };
    };
  }

  it("renders only a single primary Save button when stopped or when editing non-restart fields on a running profile (AC-004)", async () => {
    // 1. Stopped profile + runtime field change -> single Save button
    const stoppedStub = makeLifecycleStub({ observedState: "stopped" });
    const stoppedView = renderDialog(stoppedStub, vi.fn());
    const stoppedDialog = await screen.findByTestId("env-edit-dialog");
    await waitFor(() => expect(stoppedStub.profiles.getRuntime).toHaveBeenCalled());

    fireEvent.click(within(stoppedDialog).getByTestId("profile-form-reseed"));
    expect(within(stoppedDialog).getByTestId("profile-form-submit")).toBeInTheDocument();
    expect(within(stoppedDialog).queryByTestId("profile-form-submit-restart")).toBeNull();
    stoppedView.unmount();

    // 2. Running profile + metadata/instant changes only (name, notes, disable_idle_sleep) -> single Save button
    const runningStub = makeLifecycleStub({ observedState: "running", configPending: false });
    renderDialog(runningStub, vi.fn());
    const runningDialog = await screen.findByTestId("env-edit-dialog");
    await waitFor(() => expect(runningStub.profiles.getRuntime).toHaveBeenCalled());

    fireEvent.change(within(runningDialog).getByTestId("profile-form-name"), {
      target: { value: "Hot Metadata Only" },
    });
    fireEvent.change(within(runningDialog).getByTestId("profile-form-notes"), {
      target: { value: "No restart needed" },
    });
    const sleepBox = within(
      within(runningDialog).getByTestId("profile-form-advanced"),
    ).getByRole("checkbox", { name: /never auto-sleep|不要自动休眠/i });
    fireEvent.click(sleepBox);

    expect(within(runningDialog).getByTestId("profile-form-submit")).toBeInTheDocument();
    expect(within(runningDialog).queryByTestId("profile-form-submit-restart")).toBeNull();
  });

  it("renders secondary Save + single primary Save & Restart on running profile with runtime edits, and Save only patches without restart (AC-004/AC-005)", async () => {
    const stub = makeLifecycleStub({ observedState: "running", configPending: false });
    const onOpenChange = vi.fn();
    renderDialog(stub, onOpenChange);

    const dialog = await screen.findByTestId("env-edit-dialog");
    await waitFor(() => expect(stub.profiles.getRuntime).toHaveBeenCalled());

    // Modify runtime field (fingerprint_seed via reseed)
    fireEvent.click(within(dialog).getByTestId("profile-form-reseed"));

    const saveBtn = await within(dialog).findByTestId("profile-form-submit");
    const restartBtn = within(dialog).getByTestId("profile-form-submit-restart");
    expect(saveBtn.className).toContain("bg-surface-subtle");
    expect(restartBtn.className).toContain("bg-accent");
    expect(restartBtn).toHaveTextContent(/Save & Restart|保存并重启/);

    // DESIGN.md: at most one primary (bg-accent token) action button in the dialog
    const primaryButtons = Array.from(dialog.querySelectorAll("button")).filter((btn) =>
      btn.className.split(/\s+/).includes("bg-accent"),
    );
    expect(primaryButtons).toHaveLength(1);
    expect(primaryButtons[0]).toBe(restartBtn);

    // Clicking "Save changes" ONLY calls PATCH, never stops/restarts
    fireEvent.click(saveBtn);
    await waitFor(() => expect(stub.profiles.update).toHaveBeenCalledTimes(1));
    expect(stub.callOrder).toEqual(["patch"]);
    expect(stub.profiles.stop).not.toHaveBeenCalled();
    expect(stub.profiles.setDesiredState).not.toHaveBeenCalled();
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
  });

  it("executes PATCH then applyConfigRestart sequentially on Save & Restart, disabling both buttons while in-flight (AC-005)", async () => {
    let releasePatch!: () => void;
    const baseStub = makeLifecycleStub({ observedState: "running" });
    const origUpdate = baseStub.profiles.update;
    baseStub.profiles.update = vi.fn(async (id: string, data: Record<string, unknown>) => {
      await new Promise<void>((resolve) => {
        releasePatch = resolve;
      });
      return origUpdate(id, data);
    });

    const onOpenChange = vi.fn();
    renderDialog(baseStub, onOpenChange);
    const dialog = await screen.findByTestId("env-edit-dialog");
    await waitFor(() => expect(baseStub.profiles.getRuntime).toHaveBeenCalled());

    // Switch locale to zh-CN (also auto-binds include_cjk_fonts: true)
    fireEvent.click(
      within(within(dialog).getByTestId("profile-form-locale")).getByRole("combobox"),
    );
    fireEvent.click(await screen.findByRole("option", { name: /Chinese|中文/ }));

    const saveBtn = within(dialog).getByTestId("profile-form-submit");
    const restartBtn = within(dialog).getByTestId("profile-form-submit-restart");
    fireEvent.click(restartBtn);

    // Both buttons disable immediately and stop has NOT started before PATCH resolves
    await waitFor(() => expect(restartBtn).toBeDisabled());
    expect(saveBtn).toBeDisabled();
    expect(baseStub.profiles.stop).not.toHaveBeenCalled();

    // Extra clicks while disabled must not fire duplicate requests
    fireEvent.click(restartBtn);
    fireEvent.click(saveBtn);
    expect(baseStub.profiles.update).toHaveBeenCalledTimes(1);

    releasePatch();

    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
    expect(baseStub.callOrder).toEqual(["patch", "stop", "start:running"]);
    expect(baseStub.profiles.update.mock.calls[0]?.[1]).toEqual({
      locale: "zh-CN",
      include_cjk_fonts: true,
      timezone: "Asia/Shanghai",
    });
  });

  it("never triggers restart and keeps dialog open with error banner when PATCH fails on Save & Restart (AC-005)", async () => {
    const stub = makeLifecycleStub({ observedState: "running", failUpdate: true });
    const onOpenChange = vi.fn();
    renderDialog(stub, onOpenChange);
    const dialog = await screen.findByTestId("env-edit-dialog");
    await waitFor(() => expect(stub.profiles.getRuntime).toHaveBeenCalled());

    fireEvent.click(within(dialog).getByTestId("profile-form-reseed"));
    fireEvent.click(await within(dialog).findByTestId("profile-form-submit-restart"));

    expect(await screen.findByTestId("env-edit-error")).toHaveTextContent(/patch rejected/);
    expect(stub.callOrder).toEqual(["patch"]);
    expect(stub.profiles.stop).not.toHaveBeenCalled();
    expect(stub.profiles.setDesiredState).not.toHaveBeenCalled();
    expect(onOpenChange).not.toHaveBeenCalledWith(false);
  });

  it("immediately shows Save & Restart when config_pending is already true on open and restarts without redundant PATCH (AC-004/AC-005)", async () => {
    const pendingStub = makeLifecycleStub({
      observedState: "running",
      configPending: true,
    });
    const onOpenChange = vi.fn();
    renderDialog(pendingStub, onOpenChange);
    const dialog = await screen.findByTestId("env-edit-dialog");
    const restartBtn = await within(dialog).findByTestId("profile-form-submit-restart");
    expect(within(dialog).getByTestId("profile-form-submit").className).toContain(
      "bg-surface-subtle",
    );
    fireEvent.click(restartBtn);
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
    expect(pendingStub.callOrder).toEqual(["stop", "start:running"]);
    expect(pendingStub.profiles.update).not.toHaveBeenCalled();
  });

  it("retries restart cleanly without redundant PATCH if restart fails once after PATCH succeeded (AC-005)", async () => {
    const stub = makeLifecycleStub({
      observedState: "running",
      configPending: false,
      failStopOnce: true,
    });
    const onOpenChange = vi.fn();
    renderDialog(stub, onOpenChange);
    const dialog = await screen.findByTestId("env-edit-dialog");
    await waitFor(() => expect(stub.profiles.getRuntime).toHaveBeenCalled());

    fireEvent.click(within(dialog).getByTestId("profile-form-reseed"));
    const restartBtn = await within(dialog).findByTestId("profile-form-submit-restart");
    fireEvent.click(restartBtn);

    // First attempt: PATCH succeeds, stop fails -> shows error, keeps dialog open
    expect(await screen.findByTestId("env-edit-error")).toHaveTextContent(/stop failed/);
    expect(stub.callOrder).toEqual(["patch", "stop"]);
    expect(onOpenChange).not.toHaveBeenCalledWith(false);

    // Retry Save & Restart without new edits -> skips redundant PATCH and completes restart
    fireEvent.click(within(dialog).getByTestId("profile-form-submit-restart"));
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
    expect(stub.callOrder).toEqual(["patch", "stop", "stop", "start:running"]);
  });
});
