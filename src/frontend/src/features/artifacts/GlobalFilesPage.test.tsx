import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import "@testing-library/jest-dom/vitest";
import { I18nProvider } from "../../i18n";
import { ThemeProvider } from "../../theme";
import { ToastProvider } from "../../shared/ui";
import { ApiClientContext } from "../../shared/api/client_context";
import type { ApiClient } from "../../shared/api/client";
import type {
  ArtifactBatchResponse,
  ArtifactCollectionPage,
  GlobalArtifactResponse,
} from "../../shared/api/types";
import { GlobalFilesPage } from "./GlobalFilesPage";
import { artifactKeys } from "./useArtifacts";

function artifact(
  id: string,
  profile_id: string,
  profile_name: string,
  display_number: number,
  name: string,
  overrides: Partial<GlobalArtifactResponse> = {},
): GlobalArtifactResponse {
  return {
    id,
    profile_id,
    profile_name,
    profile_display_number: display_number,
    name,
    size: 2048,
    kind: "upload",
    state: "ready",
    content_type: "text/csv",
    sha256: "0".repeat(64),
    container_path: `/exchange/uploads/${id}/${name}`,
    created_at: "2026-01-01T00:00:00Z",
    ...overrides,
  };
}

const a1 = artifact("a1", "p1", "Alpha", 1, "report.csv");
const a2 = artifact("a2", "p2", "Beta", 2, "notes.txt", {
  kind: "download",
  size: 512,
});
const a3 = artifact("a3", "p2", "Beta", 2, "archive.zip", {
  size: 4096,
});

const profiles = [
  { id: "p1", name: "Alpha", display_number: 1 },
  { id: "p2", name: "Beta", display_number: 2 },
];

type CollectionParams = {
  profile_id?: string;
  kind?: "upload" | "download";
  search?: string;
  page?: number;
  page_size?: number;
};

function pageOf(
  items: GlobalArtifactResponse[],
  total = items.length,
  page = 1,
  page_size = 50,
): ArtifactCollectionPage {
  return { items, total, page, page_size };
}

function makeStub() {
  const spies = {
    artifacts: {
      list: vi.fn(async () => []),
      listCollection: vi.fn(
        async (_params: CollectionParams = {}): Promise<ArtifactCollectionPage> =>
          pageOf([a1, a2]),
      ),
      upload: vi.fn(),
      delete: vi.fn(async () => undefined),
      batchDelete: vi.fn(),
      batchCopy: vi.fn(),
      batchMove: vi.fn(),
      batchDownload: vi.fn(),
      downloadUrl: vi.fn(),
    },
    profiles: {
      list: vi.fn(async () => profiles),
    },
  };
  return { client: spies as unknown as ApiClient, spies };
}

let stub: ReturnType<typeof makeStub>;

function renderPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  const view = render(
    <QueryClientProvider client={queryClient}>
      <I18nProvider>
        <ThemeProvider>
          <ToastProvider>
            <ApiClientContext.Provider value={stub.client}>
              <GlobalFilesPage />
            </ApiClientContext.Provider>
          </ToastProvider>
        </ThemeProvider>
      </I18nProvider>
    </QueryClientProvider>,
  );
  return { ...view, queryClient };
}

function checkbox(name: string): HTMLElement {
  return screen.getByRole("checkbox", { name });
}

async function chooseOption(testId: string, label: string) {
  const filter = screen.getByTestId(testId);
  fireEvent.click(within(filter).getByRole("combobox"));
  fireEvent.click(await screen.findByRole("option", { name: label }));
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

describe("GlobalFilesPage", () => {
  it("shows loading, error with retry, empty state, and cross-environment row metadata", async () => {
    let resolveFirst!: (value: ArtifactCollectionPage) => void;
    stub.spies.artifacts.listCollection.mockReturnValueOnce(
      new Promise<ArtifactCollectionPage>((resolve) => {
        resolveFirst = resolve;
      }),
    );
    const view = renderPage();
    expect(screen.getByTestId("global-files-loading")).toBeInTheDocument();
    await act(async () => {
      resolveFirst(pageOf([a1, a2]));
    });
    const rows = await screen.findAllByTestId("global-artifact-item");
    expect(rows).toHaveLength(2);
    expect(rows[0]).toHaveTextContent("#1 Alpha");
    expect(rows[0]).toHaveTextContent("report.csv");
    expect(rows[0]).toHaveTextContent("2.0 KB");
    expect(rows[0]).toHaveTextContent("Uploaded");
    expect(rows[1]).toHaveTextContent("#2 Beta");
    expect(rows[1]).toHaveTextContent("Downloaded by the browser");
    expect(rows[1]).toHaveTextContent(new Date(a1.created_at).toLocaleString());
    view.unmount();

    stub.spies.artifacts.listCollection
      .mockRejectedValueOnce(new Error("list failed"))
      .mockResolvedValueOnce(pageOf([]));
    renderPage();
    expect(await screen.findByTestId("global-files-error")).toHaveTextContent(
      "list failed",
    );
    fireEvent.click(screen.getByTestId("global-files-retry"));
    expect(await screen.findByTestId("empty-state")).toHaveTextContent(
      "No files match the current filters.",
    );
  });

  it("queries server-side search, environment, source and pagination filters", async () => {
    localStorage.setItem("cbrowser.files.page_size", "20");
    stub.spies.artifacts.listCollection.mockImplementation(
      async (params: CollectionParams = {}) =>
        pageOf([a1], 45, params.page ?? 1, 20),
    );
    renderPage();
    await screen.findAllByTestId("global-artifact-item");
    expect(stub.spies.artifacts.listCollection).toHaveBeenLastCalledWith({
      search: undefined,
      profile_id: undefined,
      kind: undefined,
      page: 1,
      page_size: 20,
    });
    fireEvent.change(screen.getByTestId("global-files-search"), {
      target: { value: "report" },
    });
    await waitFor(() =>
      expect(stub.spies.artifacts.listCollection).toHaveBeenLastCalledWith(
        expect.objectContaining({ search: "report", page: 1 }),
      ),
    );
    await chooseOption("global-files-profile-filter", "1 · Alpha");
    await waitFor(() =>
      expect(stub.spies.artifacts.listCollection).toHaveBeenLastCalledWith(
        expect.objectContaining({ profile_id: "p1", page: 1 }),
      ),
    );
    await chooseOption("global-files-kind-filter", "Uploaded");
    await waitFor(() =>
      expect(stub.spies.artifacts.listCollection).toHaveBeenLastCalledWith(
        expect.objectContaining({ kind: "upload", page: 1 }),
      ),
    );
    fireEvent.click(screen.getByTestId("global-files-next-page"));
    await waitFor(() =>
      expect(stub.spies.artifacts.listCollection).toHaveBeenLastCalledWith(
        expect.objectContaining({ page: 2 }),
      ),
    );
  });

  it("clamps page back to the last valid page when the total shrinks on the final page", async () => {
    localStorage.setItem("cbrowser.files.page_size", "20");
    const current = Array.from({ length: 45 }, (_, index) =>
      artifact(
        `g-${index}`,
        "p1",
        "Alpha",
        1,
        `file-${String(index).padStart(2, "0")}.txt`,
      ),
    );
    stub.spies.artifacts.listCollection.mockImplementation(
      async (params: CollectionParams = {}) => {
        const page = params.page ?? 1;
        const pageSize = params.page_size ?? 50;
        return pageOf(
          current.slice((page - 1) * pageSize, page * pageSize),
          current.length,
          page,
          pageSize,
        );
      },
    );
    const view = renderPage();
    await screen.findAllByTestId("global-artifact-item");
    fireEvent.click(screen.getByTestId("global-files-next-page"));
    await waitFor(() =>
      expect(screen.getByTestId("global-files-page-status")).toHaveTextContent(
        "2",
      ),
    );
    fireEvent.click(screen.getByTestId("global-files-next-page"));
    await waitFor(() =>
      expect(screen.getByTestId("global-files-page-status")).toHaveTextContent(
        "3",
      ),
    );
    expect(screen.getAllByTestId("global-artifact-item")).toHaveLength(5);

    current.splice(40, 5);
    await act(async () => {
      await view.queryClient.invalidateQueries({
        queryKey: artifactKeys.collectionPrefix(),
      });
    });
    await waitFor(() =>
      expect(screen.getAllByTestId("global-artifact-item")).toHaveLength(20),
    );
    expect(screen.getByTestId("global-files-page-status")).toHaveTextContent(
      "Page 2 of 2 · 40 total",
    );
    expect(screen.queryByTestId("empty-state")).not.toBeInTheDocument();
  });

  it("keeps selection across pages/filters and executes cross-environment batch actions", async () => {
    localStorage.setItem("cbrowser.files.page_size", "20");
    stub.spies.artifacts.listCollection.mockImplementation(
      async (params: CollectionParams = {}) => {
        const page = params.page ?? 1;
        const items =
          page === 2
            ? [a3]
            : params.search
              ? [a2]
              : [a1, a2];
        return pageOf(items, 45, page, 20);
      },
    );
    const view = renderPage();
    await screen.findAllByTestId("global-artifact-item");
    fireEvent.click(checkbox("Select report.csv in #1 Alpha"));
    fireEvent.click(screen.getByTestId("global-files-next-page"));
    await screen.findByText("archive.zip");
    fireEvent.click(checkbox("Select archive.zip in #2 Beta"));
    expect(screen.getByTestId("artifact-batch-count")).toHaveTextContent("2 selected");
    fireEvent.change(screen.getByTestId("global-files-search"), {
      target: { value: "notes" },
    });
    await screen.findByText("notes.txt");
    expect(screen.getByTestId("artifact-batch-count")).toHaveTextContent("2 selected");

    stub.spies.artifacts.batchCopy.mockResolvedValue({
      items: [
        {
          artifact_id: "a1",
          source_profile_id: "p1",
          status: "skipped",
          target_profile_id: "p1",
          target_artifact_id: null,
          target_name: null,
          reason: "same_profile",
          error: null,
        },
        {
          artifact_id: "a3",
          source_profile_id: "p2",
          status: "succeeded",
          target_profile_id: "p1",
          target_artifact_id: "copied-3",
          target_name: "archive_1.zip",
          reason: null,
          error: null,
        },
      ],
      succeeded: 1,
      failed: 0,
      skipped: 1,
    });
    fireEvent.click(screen.getByTestId("artifact-batch-copy"));
    await screen.findByTestId("artifact-transfer-dialog");
    await screen.findByTestId("artifact-transfer-target");
    fireEvent.click(screen.getByTestId("artifact-transfer-confirm"));
    await waitFor(() =>
      expect(stub.spies.artifacts.batchCopy).toHaveBeenCalledWith(
        ["a1", "a3"],
        "p1",
        expect.any(String),
      ),
    );
    const result = await screen.findByTestId("artifact-batch-result");
    expect(result).toHaveTextContent("1 succeeded · 0 failed · 1 skipped");
    expect(result).toHaveTextContent("Already in target environment");
    expect(result).toHaveTextContent("→ archive_1.zip");
    expect(screen.getByTestId("artifact-batch-count")).toHaveTextContent("1 selected");

    const createUrl = vi.fn(() => "blob:global");
    const revokeUrl = vi.fn();
    const originalCreate = URL.createObjectURL;
    const originalRevoke = URL.revokeObjectURL;
    URL.createObjectURL = createUrl;
    URL.revokeObjectURL = revokeUrl;
    const clickSpy = vi
      .spyOn(HTMLAnchorElement.prototype, "click")
      .mockImplementation(() => undefined);
    try {
      stub.spies.artifacts.batchDownload.mockResolvedValue({
        blob: new Blob(["zip"]),
        filename: "cbrowser-files-global.zip",
      });
      fireEvent.click(screen.getByTestId("artifact-batch-download"));
      await waitFor(() =>
        expect(stub.spies.artifacts.batchDownload).toHaveBeenCalledWith(
          ["a1"],
          expect.any(String),
        ),
      );
      expect(clickSpy).toHaveBeenCalledTimes(1);
    } finally {
      URL.createObjectURL = originalCreate;
      URL.revokeObjectURL = originalRevoke;
    }

    stub.spies.artifacts.batchDelete.mockResolvedValue({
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
      ],
      succeeded: 1,
      failed: 0,
      skipped: 0,
    } satisfies ArtifactBatchResponse);
    fireEvent.click(screen.getByTestId("artifact-batch-delete"));
    expect(await screen.findByTestId("artifact-delete-dialog")).toHaveTextContent(
      "Delete 1 selected file(s)?",
    );
    fireEvent.click(screen.getByTestId("artifact-delete-confirm"));
    await waitFor(() =>
      expect(stub.spies.artifacts.batchDelete).toHaveBeenCalledWith(
        ["a1"],
        expect.any(String),
      ),
    );
    expect(screen.getByTestId("artifact-batch-count")).toHaveTextContent("0 selected");

    fireEvent.click(checkbox("Select notes.txt in #2 Beta"));
    stub.spies.artifacts.batchMove.mockResolvedValue({
      items: [
        {
          artifact_id: "a2",
          source_profile_id: "p2",
          status: "succeeded",
          target_profile_id: "p1",
          target_artifact_id: "moved-2",
          target_name: "notes_1.txt",
          reason: null,
          error: null,
        },
      ],
      succeeded: 1,
      failed: 0,
      skipped: 0,
    });
    fireEvent.click(screen.getByTestId("artifact-batch-move"));
    await screen.findByTestId("artifact-transfer-dialog");
    await screen.findByTestId("artifact-transfer-target");
    fireEvent.click(screen.getByTestId("artifact-transfer-confirm"));
    await waitFor(() =>
      expect(stub.spies.artifacts.batchMove).toHaveBeenCalledWith(
        ["a2"],
        "p1",
        expect.any(String),
      ),
    );
    view.unmount();
  });
});
