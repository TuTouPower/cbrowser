/**
 * t131 atomic restart/start & ProfileEditDialog persistent dual-button contract tests (AC-005).
 *
 * Replaces retired `useProfilesQuery.wait.test.ts`, `useProfilesQuery.apply.test.tsx`,
 * and `useProfilesQuery.applyresume.test.tsx` (deleted as a whole per AGENTS.md when
 * multi-RPC client-side stop -> poll -> start was replaced by server-side atomic
 * `POST /api/v1/profiles/{id}/restart`).
 */

import { beforeAll, describe, expect, it, vi } from "vitest";
import "@testing-library/jest-dom/vitest";
import { fireEvent, render, renderHook, screen, waitFor, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { I18nProvider } from "../../i18n";
import { ThemeProvider } from "../../theme";
import { ToastProvider } from "../../shared/ui";
import { ApiClientContext } from "../../shared/api/client_context";
import type { ApiClient } from "../../shared/api/client";
import type {
  ProfileResponse,
  ProfileRuntimeProjection,
  ProfileRuntimeResponse,
} from "../../shared/api/types";
import { ProfileEditDialog } from "./ProfileEditDialog";
import { profileKeys, useApplyDisplaySettingsMutation } from "./useProfilesQuery";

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

function makeProfile(
  overrides: Partial<ProfileResponse> & { runtime?: ProfileRuntimeProjection | null } = {},
): ProfileResponse & { runtime?: ProfileRuntimeProjection | null } {
  return {
    id: "prf-176",
    name: "176",
    display_number: 95,
    fingerprint_seed: 728003,
    group_id: null,
    proxy_id: null,
    timezone: null,
    effective_timezone: "Asia/Shanghai",
    timezone_source: "host",
    locale: "zh-CN",
    screen_width: 1920,
    screen_height: 1080,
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
    user_data_dir: "/data/storage/profiles/prf-176",
    sort_order: 0,
    current_config_version: 1,
    created_at: "2026-01-01T00:00:00Z",
    updated_at: "2026-01-01T00:00:00Z",
    ...overrides,
  };
}

function makeRuntime(
  overrides: Partial<ProfileRuntimeResponse> = {},
): ProfileRuntimeResponse {
  return {
    profile_id: "prf-176",
    display_number: 95,
    desired_state: "running",
    observed_state: "running",
    runtime_instance_id: "inst_1",
    config_version: 1,
    config_pending: false,
    state_revision: 2,
    failure_count: 0,
    restart_blocked: false,
    last_exit_event_id: null,
    last_started_at: "2026-01-01T00:00:00Z",
    last_stopped_at: null,
    last_coordinator_error: null,
    updated_at: "2026-01-01T00:00:00Z",
    ...overrides,
  };
}

function renderWithProviders(
  ui: React.ReactElement,
  client: ApiClient,
  locale: "zh" | "en" = "zh",
) {
  window.localStorage.setItem("cbrowser.locale", locale);
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <MemoryRouter>
      <QueryClientProvider client={qc}>
        <I18nProvider>
          <ThemeProvider>
            <ToastProvider>
              <ApiClientContext.Provider value={client}>
                {ui}
              </ApiClientContext.Provider>
            </ToastProvider>
          </ThemeProvider>
        </I18nProvider>
      </QueryClientProvider>
    </MemoryRouter>,
  );
}

describe("t131 ProfileEditDialog persistent dual buttons and atomic restart", () => {
  it("AC-005: persistently renders '保存修改 + 保存并重启' (single bg-accent primary) for running profiles, disables both buttons in-flight, and invokes atomic restart", async () => {
    const calls: string[] = [];
    let releasePatch!: () => void;
    const onOpenChange = vi.fn();
    const runningProf = makeProfile({
      runtime: {
        desired_state: "running",
        observed_state: "running",
        config_version: 1,
        config_pending: false,
        state_revision: 1,
        failure_count: 0,
        restart_blocked: false,
        updated_at: "2026-01-01T00:00:00Z",
      },
    });
    const client = {
      profiles: {
        update: vi.fn(async (_id: string, data: Record<string, unknown>) => {
          calls.push(`patch:${Object.keys(data).join(",")}`);
          await new Promise<void>((resolve) => {
            releasePatch = resolve;
          });
          return makeProfile({ name: String(data.name ?? "176"), current_config_version: 2 });
        }),
        restart: vi.fn(async () => {
          calls.push("restart");
          return makeRuntime({ runtime_instance_id: "inst_2", config_version: 2 });
        }),
        getRuntime: vi.fn(async () => makeRuntime({ observed_state: "running" })),
        list: vi.fn(async () => [runningProf]),
        get: vi.fn(async () => runningProf),
      },
      groups: { list: vi.fn(async () => []) },
      proxies: { list: vi.fn(async () => []) },
      extensions: { list: vi.fn(async () => ({ items: [] })) },
    } as unknown as ApiClient;

    renderWithProviders(
      <ProfileEditDialog open={true} profile={runningProf} onOpenChange={onOpenChange} />,
      client,
    );

    const dialog = await screen.findByTestId("env-edit-dialog");
    const saveBtn = await within(dialog).findByTestId("profile-form-submit");
    const restartBtn = await within(dialog).findByTestId("profile-form-submit-restart");
    expect(saveBtn).toHaveTextContent("保存修改");
    expect(restartBtn).toHaveTextContent("保存并重启");

    const primaryButtons = Array.from(dialog.querySelectorAll("button")).filter(
      (btn): btn is HTMLButtonElement =>
        btn.className.split(/\s+/).includes("bg-accent"),
    );
    expect(primaryButtons).toHaveLength(1);
    expect(primaryButtons[0]).toBe(restartBtn);

    fireEvent.change(within(dialog).getByTestId("profile-form-name"), {
      target: { value: "176-new" },
    });
    fireEvent.click(restartBtn);

    await waitFor(() => expect(restartBtn).toBeDisabled());
    expect(saveBtn).toBeDisabled();
    fireEvent.click(restartBtn);
    fireEvent.click(saveBtn);
    expect(calls).toEqual(["patch:name"]);

    releasePatch();
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
    expect(calls).toEqual(["patch:name", "restart"]);
  });

  it("AC-005: persistently renders 'Save changes + Save & Start' for stopped/sleeping/error profiles, blocks start on PATCH error, and skips redundant PATCH when retrying after restart error", async () => {
    const calls: string[] = [];
    const onOpenChange = vi.fn();
    const stoppedProf = makeProfile({
      runtime: {
        desired_state: "stopped",
        observed_state: "stopped",
        config_version: 1,
        config_pending: false,
        state_revision: 1,
        failure_count: 0,
        restart_blocked: false,
        updated_at: "2026-01-01T00:00:00Z",
      },
    });
    let failPatch = true;
    let failRestartOnce = true;
    const client = {
      profiles: {
        update: vi.fn(async () => {
          calls.push("patch");
          if (failPatch) {
            throw new Error("invalid configuration");
          }
          return makeProfile({ notes: "updated", current_config_version: 2 });
        }),
        restart: vi.fn(async () => {
          calls.push("restart");
          if (failRestartOnce) {
            failRestartOnce = false;
            throw new Error("sandbox busy");
          }
          return makeRuntime({ observed_state: "running", runtime_instance_id: "inst_started" });
        }),
        getRuntime: vi.fn(async () =>
          makeRuntime({ desired_state: "stopped", observed_state: "stopped", runtime_instance_id: null }),
        ),
        list: vi.fn(async () => [stoppedProf]),
        get: vi.fn(async () => stoppedProf),
      },
      groups: { list: vi.fn(async () => []) },
      proxies: { list: vi.fn(async () => []) },
      extensions: { list: vi.fn(async () => ({ items: [] })) },
    } as unknown as ApiClient;

    renderWithProviders(
      <ProfileEditDialog open={true} profile={stoppedProf} onOpenChange={onOpenChange} />,
      client,
      "en",
    );

    const saveBtn = await screen.findByTestId("profile-form-submit");
    const startBtn = await screen.findByTestId("profile-form-submit-restart");
    expect(saveBtn).toHaveTextContent("Save changes");
    expect(startBtn).toHaveTextContent("Save & Start");

    fireEvent.change(screen.getByTestId("profile-form-notes"), {
      target: { value: "updated" },
    });

    fireEvent.click(startBtn);
    await waitFor(() => expect(screen.getByTestId("env-edit-error")).toBeInTheDocument());
    expect(calls).toEqual(["patch"]);
    expect(onOpenChange).not.toHaveBeenCalled();

    failPatch = false;
    fireEvent.click(startBtn);
    await waitFor(() =>
      expect(screen.getByTestId("env-edit-error")).toHaveTextContent(/sandbox busy/),
    );
    expect(calls).toEqual(["patch", "patch", "restart"]);

    fireEvent.click(startBtn);
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
    expect(calls).toEqual(["patch", "patch", "restart", "restart"]);
  });

  it("AC-005: renders '保存并重启' when runtime is starting and '保存并启动' when runtime is sleeping or error", async () => {
    const startingProf = makeProfile({
      id: "prf-starting",
      runtime: {
        desired_state: "running",
        observed_state: "starting",
        config_version: 1,
        config_pending: false,
        state_revision: 1,
        failure_count: 0,
        restart_blocked: false,
        updated_at: "2026-01-01T00:00:00Z",
      },
    });
    const errorProf = makeProfile({
      id: "prf-error",
      runtime: {
        desired_state: "stopped",
        observed_state: "error",
        config_version: 1,
        config_pending: false,
        state_revision: 1,
        failure_count: 2,
        restart_blocked: false,
        updated_at: "2026-01-01T00:00:00Z",
      },
    });
    const sleepingProf = makeProfile({
      id: "prf-sleeping",
      runtime: {
        desired_state: "stopped",
        observed_state: "stopped",
        config_version: 1,
        config_pending: false,
        state_revision: 2,
        failure_count: 0,
        restart_blocked: false,
        updated_at: "2026-01-01T00:00:00Z",
      },
    });
    const makeStateClient = (observed: ProfileRuntimeResponse["observed_state"]) =>
      ({
        profiles: {
          update: vi.fn(async () => startingProf),
          restart: vi.fn(async () => makeRuntime({ observed_state: "running" })),
          getRuntime: vi.fn(async () => makeRuntime({ observed_state: observed })),
          list: vi.fn(async () => [startingProf, errorProf]),
          get: vi.fn(async () => startingProf),
        },
        groups: { list: vi.fn(async () => []) },
        proxies: { list: vi.fn(async () => []) },
        extensions: { list: vi.fn(async () => ({ items: [] })) },
      }) as unknown as ApiClient;

    const { unmount } = renderWithProviders(
      <ProfileEditDialog
        open={true}
        profile={startingProf}
        onOpenChange={vi.fn()}
      />,
      makeStateClient("starting"),
      "zh",
    );
    expect(await screen.findByTestId("profile-form-submit-restart")).toHaveTextContent(
      "保存并重启",
    );
    unmount();

    const r2 = renderWithProviders(
      <ProfileEditDialog
        open={true}
        profile={errorProf}
        onOpenChange={vi.fn()}
      />,
      makeStateClient("error"),
      "zh",
    );
    expect(await screen.findByTestId("profile-form-submit-restart")).toHaveTextContent(
      "保存并启动",
    );
    r2.unmount();

    // Sleeping runtime (projected as stopped by API, or internal sleeping cast) also renders 保存并启动
    renderWithProviders(
      <ProfileEditDialog
        open={true}
        profile={sleepingProf}
        onOpenChange={vi.fn()}
      />,
      makeStateClient("sleeping" as unknown as ProfileRuntimeResponse["observed_state"]),
      "zh",
    );
    expect(await screen.findByTestId("profile-form-submit-restart")).toHaveTextContent(
      "保存并启动",
    );
  });

  it("AC-005: clicking primary 'Save & Restart' or 'Save & Start' with zero field edits skips PATCH and calls atomic restart directly", async () => {
    for (const observed of ["running", "stopped"] as const) {
      const updateSpy = vi.fn(async () => makeProfile());
      const restartSpy = vi.fn(async () => makeRuntime({ observed_state: "running" }));
      const onOpenChange = vi.fn();
      const prof = makeProfile({
        runtime: {
          desired_state: observed,
          observed_state: observed,
          config_version: 1,
          config_pending: observed === "running",
          state_revision: 1,
          failure_count: 0,
          restart_blocked: false,
          updated_at: "2026-01-01T00:00:00Z",
        },
      });
      const client = {
        profiles: {
          update: updateSpy,
          restart: restartSpy,
          getRuntime: vi.fn(async () => makeRuntime({ observed_state: observed })),
          list: vi.fn(async () => [prof]),
          get: vi.fn(async () => prof),
        },
        groups: { list: vi.fn(async () => []) },
        proxies: { list: vi.fn(async () => []) },
        extensions: { list: vi.fn(async () => ({ items: [] })) },
      } as unknown as ApiClient;

      const { unmount } = renderWithProviders(
        <ProfileEditDialog open={true} profile={prof} onOpenChange={onOpenChange} />,
        client,
        "en",
      );
      const primaryBtn = await screen.findByTestId("profile-form-submit-restart");
      fireEvent.click(primaryBtn);
      await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
      expect(updateSpy).not.toHaveBeenCalled();
      expect(restartSpy).toHaveBeenCalledTimes(1);
      unmount();
    }
  });

  it("AC-005: clicking secondary '保存修改' submits PATCH only and never triggers atomic restart", async () => {
    const updateSpy = vi.fn(async () => makeProfile({ name: "SavedOnly" }));
    const restartSpy = vi.fn(async () => makeRuntime());
    const onOpenChange = vi.fn();
    const prof = makeProfile({
      runtime: {
        desired_state: "running",
        observed_state: "running",
        config_version: 1,
        config_pending: false,
        state_revision: 1,
        failure_count: 0,
        restart_blocked: false,
        updated_at: "2026-01-01T00:00:00Z",
      },
    });
    const client = {
      profiles: {
        update: updateSpy,
        restart: restartSpy,
        getRuntime: vi.fn(async () => makeRuntime({ observed_state: "running" })),
        list: vi.fn(async () => [prof]),
        get: vi.fn(async () => prof),
      },
      groups: { list: vi.fn(async () => []) },
      proxies: { list: vi.fn(async () => []) },
      extensions: { list: vi.fn(async () => ({ items: [] })) },
    } as unknown as ApiClient;

    renderWithProviders(
      <ProfileEditDialog open={true} profile={prof} onOpenChange={onOpenChange} />,
      client,
      "zh",
    );

    const saveBtn = await screen.findByTestId("profile-form-submit");
    fireEvent.change(screen.getByTestId("profile-form-name"), {
      target: { value: "SavedOnly" },
    });
    fireEvent.click(saveBtn);
    await waitFor(() => expect(onOpenChange).toHaveBeenCalledWith(false));
    expect(updateSpy).toHaveBeenCalledTimes(1);
    expect(restartSpy).not.toHaveBeenCalled();
  });

  it("AC-005: useApplyDisplaySettingsMutation forwards stable actionKey to atomic profiles.restart and updates runtime cache", async () => {
    const keys: string[] = [];
    const expected = makeRuntime({
      profile_id: "prf-176",
      runtime_instance_id: "inst_atomic",
      config_version: 5,
      config_pending: false,
    });
    const client = {
      profiles: {
        restart: vi.fn(async (_id: string, key?: string) => {
          keys.push(key ?? "");
          return expected;
        }),
      },
    } as unknown as ApiClient;
    const qc = new QueryClient({
      defaultOptions: { mutations: { retry: false } },
    });
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={qc}>{children}</QueryClientProvider>
    );
    const { result } = renderHook(() => useApplyDisplaySettingsMutation(client), {
      wrapper,
    });
    const res = await result.current.mutateAsync("prf-176");
    expect(res).toEqual(expected);
    expect(keys).toHaveLength(1);
    expect(keys[0]).not.toBe("");
    expect(qc.getQueryData(profileKeys.runtime("prf-176"))).toEqual(expected);
  });
});
