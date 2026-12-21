import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import "@testing-library/jest-dom/vitest";
import { I18nProvider } from "../../i18n";
import { ThemeProvider } from "../../theme";
import { ToastProvider } from "../../shared/ui";
import { ApiClientContext } from "../../shared/api/client_context";
import type { ApiClient } from "../../shared/api/client";
import type { ArtifactBatchResponse, ArtifactResponse } from "../../shared/api/types";
import { ProfileFilesTab } from "./ProfileFilesTab";
import { artifactKeys } from "./useArtifacts";

const artifacts: ArtifactResponse[] = [
  {
    id: "a1",
    profile_id: "p1",
    name: "report.csv",
    size: 2048,
    kind: "upload",
    state: "ready",
    content_type: "text/csv",
    sha256: "0".repeat(64),
    container_path: "/exchange/uploads/a1/report.csv",
    created_at: "2026-01-01T00:00:00Z",
  },
  {
    id: "a2",
    profile_id: "p1",
    name: "notes.txt",
    size: 512,
    kind: "download",
    state: "ready",
    content_type: "text/plain",
    sha256: "1".repeat(64),
    container_path: "/exchange/downloads/a2/notes.txt",
    created_at: "2026-01-02T00:00:00Z",
  },
];

const p2Artifact: ArtifactResponse = {
  ...artifacts[0]!,
  id: "b1",
  profile_id: "p2",
  name: "other.txt",
};

function makeStub() {
  const spies = {
    artifacts: {
      list: vi.fn(async (profileId: string) =>
        profileId === "p2" ? [p2Artifact] : artifacts,
      ),
      listCollection: vi.fn(),
      upload: vi.fn(),
      delete: vi.fn(async () => undefined),
      batchDelete: vi.fn(),
      batchCopy: vi.fn(),
      batchMove: vi.fn(),
      batchDownload: vi.fn(),
      downloadUrl: vi.fn(
        (profileId: string, artifactId: string) =>
          `/api/v1/profiles/${profileId}/artifacts/${artifactId}`,
      ),
    },
    profiles: {
      list: vi.fn(async () => [
        { id: "p1", name: "Current", display_number: 1 },
        { id: "p2", name: "Target", display_number: 2 },
      ]),
    },
  };
  return { client: spies as unknown as ApiClient, spies };
}

let stub: ReturnType<typeof makeStub>;

function tree(profileId: string, queryClient: QueryClient, client: ApiClient) {
  return (
    <QueryClientProvider client={queryClient}>
      <I18nProvider>
        <ThemeProvider>
          <ToastProvider>
            <ApiClientContext.Provider value={client}>
              <ProfileFilesTab profileId={profileId} />
            </ApiClientContext.Provider>
          </ToastProvider>
        </ThemeProvider>
      </I18nProvider>
    </QueryClientProvider>
  );
}

function renderTab(profileId = "p1") {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const view = render(tree(profileId, queryClient, stub.client));
  return { ...view, queryClient };
}

function checkbox(name: string): HTMLElement {
  return screen.getByRole("checkbox", { name });
}

beforeAll(() => {
  if (!Element.prototype.scrollIntoView) {
    Element.prototype.scrollIntoView = () => undefined;
  }
  if (!HTMLElement.prototype.hasPointerCapture) {
    HTMLElement.prototype.hasPointerCapture = () => false;
  }
  if (!HTMLElement.prototype.releasePointerCapture) {
    HTMLElement.prototype.releasePointerCapture = () => undefined;
  }
});

beforeEach(() => {
  localStorage.clear();
  stub = makeStub();
  vi.restoreAllMocks();
});

function listByProfile(profileId: string) {
  return profileId === "p2" ? [p2Artifact] : artifacts;
}

describe("ProfileFilesTab batch management", () => {
  it("selects files in list/card views, supports select-all, prunes vanished items and clears on environment switch", async () => {
    const view = renderTab();
    await screen.findAllByTestId("artifact-item");
    expect(screen.getByTestId("artifact-batch-count")).toHaveTextContent("0 selected");
    expect(screen.getByTestId("artifact-batch-download")).toBeDisabled();
    expect(screen.getByTestId("artifact-batch-delete")).toBeDisabled();

    fireEvent.click(checkbox("Select report.csv"));
    expect(screen.getByTestId("artifact-batch-count")).toHaveTextContent("1 selected");

    fireEvent.click(screen.getByTestId("files-layout-card"));
    expect(checkbox("Select report.csv")).toHaveAttribute("aria-checked", "true");
    fireEvent.click(checkbox("Select all files"));
    expect(screen.getByTestId("artifact-batch-count")).toHaveTextContent("2 selected");
    expect(checkbox("Select notes.txt")).toHaveAttribute("aria-checked", "true");
    fireEvent.click(checkbox("Select all files"));
    expect(screen.getByTestId("artifact-batch-count")).toHaveTextContent("0 selected");

    fireEvent.click(checkbox("Select report.csv"));
    stub.spies.artifacts.list.mockImplementation(async () => [artifacts[1]!]);
    await act(async () => {
      await view.queryClient.invalidateQueries({
        queryKey: artifactKeys.list("p1"),
      });
    });
    await waitFor(() =>
      expect(screen.getByTestId("artifact-batch-count")).toHaveTextContent(
        "0 selected",
      ),
    );
    expect(screen.queryByText("report.csv")).not.toBeInTheDocument();

    stub.spies.artifacts.list.mockImplementation(async (profileId: string) =>
      listByProfile(profileId),
    );
    await act(async () => {
      await view.queryClient.invalidateQueries({
        queryKey: artifactKeys.list("p1"),
      });
    });
    await screen.findByText("report.csv");
    fireEvent.click(checkbox("Select report.csv"));
    expect(screen.getByTestId("artifact-batch-count")).toHaveTextContent("1 selected");
    view.rerender(tree("p2", view.queryClient, stub.client));
    await screen.findByText("other.txt");
    await waitFor(() =>
      expect(screen.getByTestId("artifact-batch-count")).toHaveTextContent(
        "0 selected",
      ),
    );
  });

  it("confirms batch delete with count and names, disables duplicate submit, keeps failed selection and reports partial results", async () => {
    const view = renderTab();
    await screen.findAllByTestId("artifact-item");
    fireEvent.click(checkbox("Select report.csv"));
    fireEvent.click(checkbox("Select notes.txt"));
    fireEvent.click(screen.getByTestId("artifact-batch-delete"));
    const dialog = await screen.findByTestId("artifact-delete-dialog");
    expect(dialog).toHaveTextContent("Delete 2 selected file(s)?");
    expect(dialog).toHaveTextContent("report.csv");
    expect(dialog).toHaveTextContent("notes.txt");

    let resolveDelete!: (value: ArtifactBatchResponse) => void;
    const pending = new Promise<ArtifactBatchResponse>((resolve) => {
      resolveDelete = resolve;
    });
    stub.spies.artifacts.batchDelete.mockReturnValue(pending);
    const confirm = screen.getByTestId("artifact-delete-confirm");
    fireEvent.click(confirm);
    await waitFor(() =>
      expect(stub.spies.artifacts.batchDelete).toHaveBeenCalledTimes(1),
    );
    expect(confirm).toBeDisabled();
    fireEvent.click(confirm);
    expect(stub.spies.artifacts.batchDelete).toHaveBeenCalledTimes(1);
    expect(stub.spies.artifacts.batchDelete).toHaveBeenCalledWith(
      ["a1", "a2"],
      expect.any(String),
    );

    await act(async () => {
      resolveDelete({
        items: [
          {
            artifact_id: "a1",
            source_profile_id: "p1",
            status: "succeeded",
            target_profile_id: null,
            target_artifact_id: null,
            target_name: null,
            reason: null,
            error: null,
          },
          {
            artifact_id: "a2",
            source_profile_id: "p1",
            status: "failed",
            target_profile_id: null,
            target_artifact_id: null,
            target_name: null,
            reason: null,
            error: {
              error: "artifact_delete_failed",
              message: "disk full",
              retryable: false,
            },
          },
        ],
        succeeded: 1,
        failed: 1,
        skipped: 0,
      });
    });
    await waitFor(() =>
      expect(screen.queryByTestId("artifact-delete-dialog")).not.toBeInTheDocument(),
    );
    expect(await screen.findByTestId("artifact-batch-summary")).toHaveTextContent(
      "1 succeeded · 1 failed · 0 skipped",
    );
    const resultItems = screen.getAllByTestId("artifact-batch-result-item");
    expect(resultItems).toHaveLength(2);
    expect(resultItems[1]).toHaveTextContent("notes.txt");
    expect(resultItems[1]).toHaveTextContent("disk full");
    expect(screen.getByTestId("artifact-batch-count")).toHaveTextContent("1 selected");
    expect(checkbox("Select notes.txt")).toHaveAttribute("aria-checked", "true");
    expect(checkbox("Select report.csv")).toHaveAttribute("aria-checked", "false");
    view.unmount();
  });

  it("surfaces top-level batch API failures without unhandled errors", async () => {
    renderTab();
    await screen.findAllByTestId("artifact-item");
    fireEvent.click(checkbox("Select report.csv"));
    stub.spies.artifacts.batchDelete.mockRejectedValue(new Error("network down"));
    fireEvent.click(screen.getByTestId("artifact-batch-delete"));
    fireEvent.click(await screen.findByTestId("artifact-delete-confirm"));
    expect(await screen.findByTestId("artifact-batch-error")).toHaveTextContent(
      "network down",
    );
    expect(screen.getByTestId("artifact-batch-count")).toHaveTextContent("1 selected");
  });

  it("downloads selected files as one ZIP archive and shows archive filename", async () => {
    const createUrl = vi.fn(() => "blob:archive");
    const revokeUrl = vi.fn();
    const originalCreate = URL.createObjectURL;
    const originalRevoke = URL.revokeObjectURL;
    URL.createObjectURL = createUrl;
    URL.revokeObjectURL = revokeUrl;
    const clickSpy = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(() => undefined);
    try {
      renderTab();
      await screen.findAllByTestId("artifact-item");
      stub.spies.artifacts.batchDownload.mockResolvedValue({
        blob: new Blob(["zip-bytes"], { type: "application/zip" }),
        filename: "cbrowser-files-test.zip",
      });
      fireEvent.click(checkbox("Select report.csv"));
      fireEvent.click(checkbox("Select notes.txt"));
      fireEvent.click(screen.getByTestId("artifact-batch-download"));
      await waitFor(() =>
        expect(stub.spies.artifacts.batchDownload).toHaveBeenCalledWith(
          ["a1", "a2"],
          expect.any(String),
        ),
      );
      expect(await screen.findByTestId("artifact-batch-result")).toHaveTextContent(
        "cbrowser-files-test.zip",
      );
      expect(createUrl).toHaveBeenCalledWith(expect.any(Blob));
      expect(clickSpy).toHaveBeenCalledTimes(1);
      expect(revokeUrl).toHaveBeenCalledWith("blob:archive");
    } finally {
      URL.createObjectURL = originalCreate;
      URL.revokeObjectURL = originalRevoke;
    }
  });

  it("shows target environment load errors with retry instead of an empty-target message", async () => {
    renderTab();
    await screen.findAllByTestId("artifact-item");
    stub.spies.profiles.list.mockRejectedValueOnce(new Error("profiles down"));
    fireEvent.click(checkbox("Select report.csv"));
    fireEvent.click(screen.getByTestId("artifact-batch-copy"));
    expect(await screen.findByTestId("artifact-transfer-error")).toHaveTextContent(
      "profiles down",
    );
    expect(
      screen.queryByText("No other environment is available."),
    ).not.toBeInTheDocument();
    expect(screen.getByTestId("artifact-transfer-confirm")).toBeDisabled();
    fireEvent.click(screen.getByTestId("artifact-transfer-retry"));
    expect(await screen.findByTestId("artifact-transfer-target")).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.getByTestId("artifact-transfer-confirm")).not.toBeDisabled(),
    );
  });

  it("copies and moves to a selected target excluding the current environment and reports renamed targets", async () => {
    renderTab();
    await screen.findAllByTestId("artifact-item");
    fireEvent.click(checkbox("Select report.csv"));
    fireEvent.click(screen.getByTestId("artifact-batch-copy"));
    await screen.findByTestId("artifact-transfer-dialog");
    const targetWrap = await screen.findByTestId("artifact-transfer-target");
    fireEvent.click(within(targetWrap).getByRole("combobox"));
    expect(screen.queryByRole("option", { name: /Current/ })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("option", { name: "2 · Target" }));
    stub.spies.artifacts.batchCopy.mockResolvedValue({
      items: [
        {
          artifact_id: "a1",
          source_profile_id: "p1",
          status: "succeeded",
          target_profile_id: "p2",
          target_artifact_id: "copied-1",
          target_name: "report_1.csv",
          reason: null,
          error: null,
        },
      ],
      succeeded: 1,
      failed: 0,
      skipped: 0,
    });
    fireEvent.click(screen.getByTestId("artifact-transfer-confirm"));
    await waitFor(() =>
      expect(stub.spies.artifacts.batchCopy).toHaveBeenCalledWith(
        ["a1"],
        "p2",
        expect.any(String),
      ),
    );
    const result = await screen.findByTestId("artifact-batch-result");
    expect(result).toHaveTextContent("→ report_1.csv");
    expect(screen.getByTestId("artifact-batch-count")).toHaveTextContent("0 selected");

    fireEvent.click(checkbox("Select notes.txt"));
    fireEvent.click(screen.getByTestId("artifact-batch-move"));
    await screen.findByTestId("artifact-transfer-dialog");
    await screen.findByTestId("artifact-transfer-target");
    stub.spies.artifacts.batchMove.mockResolvedValue({
      items: [
        {
          artifact_id: "a2",
          source_profile_id: "p1",
          status: "succeeded",
          target_profile_id: "p2",
          target_artifact_id: "moved-1",
          target_name: "notes.txt",
          reason: null,
          error: null,
        },
      ],
      succeeded: 1,
      failed: 0,
      skipped: 0,
    });
    fireEvent.click(screen.getByTestId("artifact-transfer-confirm"));
    await waitFor(() =>
      expect(stub.spies.artifacts.batchMove).toHaveBeenCalledWith(
        ["a2"],
        "p2",
        expect.any(String),
      ),
    );
    expect(screen.getByTestId("artifact-batch-count")).toHaveTextContent("0 selected");
  });
});
