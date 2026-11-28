import { expect, it, vi } from "vitest";
import { installViewerContext } from "./viewer_context";

it("separates the official identity key across sibling frames sharing tab storage", () => {
  const data = new Map<string, string>();
  const storage = {
    getItem: (k: string) => data.get(k) ?? null,
    setItem: (k: string, v: string) => data.set(k, v),
    removeItem: (k: string) => data.delete(k),
  };
  const make = () =>
    ({ sessionStorage: storage, navigator: {} }) as unknown as Window;
  const a = make(),
    b = make();
  installViewerContext(a, "A");
  installViewerContext(b, "B");
  a.sessionStorage.setItem("selkies_tab_id", "viewer-a");
  expect(b.sessionStorage.getItem("selkies_tab_id")).toBeNull();
  b.sessionStorage.setItem("selkies_tab_id", "viewer-b");
  expect(a.sessionStorage.getItem("selkies_tab_id")).toBe("viewer-a");
  const refreshed = make();
  installViewerContext(refreshed, "A");
  expect(refreshed.sessionStorage.getItem("selkies_tab_id")).toBe("viewer-a");
});

it("cancels background transfers permanently and permits the focused viewer", async () => {
  const frame = {};
  const host = { document: { activeElement: {} } };
  const read = vi.fn(async () => "text");
  const write = vi.fn(async () => {});
  const w = {
    sessionStorage,
    navigator: { clipboard: { readText: read, writeText: write } },
    document: { hasFocus: () => true },
    frameElement: frame,
    parent: host,
  } as unknown as Window;
  installViewerContext(w, "A");
  await expect(w.navigator.clipboard.writeText("text")).rejects.toHaveProperty(
    "name",
    "AbortError",
  );
  await expect(w.navigator.clipboard.readText()).rejects.toHaveProperty(
    "name",
    "AbortError",
  );
  expect(write).not.toHaveBeenCalled();
  expect(read).not.toHaveBeenCalled();
  host.document.activeElement = frame;
  await w.navigator.clipboard.writeText("text");
  expect(await w.navigator.clipboard.readText()).toBe("text");
});

it("discards a pending clipboard read if the user leaves and refocuses the pane", async () => {
  const events = new EventTarget();
  let resolveRead!: (value: string) => void;
  const frame = {};
  const host = { document: { activeElement: frame } };
  const win = {
    sessionStorage,
    frameElement: frame,
    parent: host,
    document: { hasFocus: () => true },
    addEventListener: events.addEventListener.bind(events),
    navigator: {
      clipboard: {
        readText: () =>
          new Promise<string>((resolve) => {
            resolveRead = resolve;
          }),
      },
    },
  } as unknown as Window;
  installViewerContext(win, "test");
  const read = win.navigator.clipboard.readText();
  events.dispatchEvent(new Event("blur"));
  resolveRead("sample");
  await expect(read).rejects.toHaveProperty("name", "AbortError");
});

it("drops promised writes on blur without invoking the native write or the client's fallback", async () => {
  const events = new EventTarget();
  const frame = {};
  const host = { document: { activeElement: frame } };
  const write = vi.fn(async () => {});
  const win = {
    sessionStorage,
    frameElement: frame,
    parent: host,
    document: { hasFocus: () => true },
    addEventListener: events.addEventListener.bind(events),
    navigator: { clipboard: { write } },
  } as unknown as Window;
  let supplyChunk!: () => void;
  const item: ClipboardItem = {
    types: ["text/plain"],
    presentationStyle: "unspecified",
    getType: () =>
      new Promise<Blob>((resolve) => {
        supplyChunk = () => resolve(new Blob(["sample"]));
      }),
  };
  installViewerContext(win, "A");
  const transfer = win.navigator.clipboard.write([item]);
  events.dispatchEvent(new Event("blur"));
  supplyChunk();
  await expect(transfer).resolves.toBeUndefined();
  expect(write).not.toHaveBeenCalled();
});

it("keeps the owner's focus through stream initialization and accepts the first native pointer gesture", () => {
  const originalFocus = vi.fn();
  class ViewerElement {
    focus = originalFocus;
  }
  ViewerElement.prototype.focus = originalFocus;
  const frame = { hasAttribute: vi.fn(() => true) };
  const host = { document: { activeElement: {} } };
  const win = {
    sessionStorage,
    frameElement: frame,
    parent: host,
    document: { hasFocus: () => true },
    navigator: {},
    HTMLElement: ViewerElement,
    event: undefined as { type: string; isTrusted: boolean } | undefined,
  };
  installViewerContext(win as unknown as Window, "A");
  ViewerElement.prototype.focus();
  expect(originalFocus).not.toHaveBeenCalled();
  win.event = { type: "pointerdown", isTrusted: true };
  ViewerElement.prototype.focus();
  expect(originalFocus).toHaveBeenCalledOnce();
});
