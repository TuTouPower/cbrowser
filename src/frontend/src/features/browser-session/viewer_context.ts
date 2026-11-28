/** Installed in the viewer realm before the official Selkies module starts. */
export function installViewerContext(win: Window, profileId: string): void {
  const storage = win.sessionStorage;
  const scopedKey = (key: string) =>
    key === "selkies_tab_id" ? `cbrowser.viewer.${profileId}.tab_id` : key;
  // Selkies and the adapter must see the very same ID when building and locking HELLO.
  const methods = {
    getItem: (key: string) => storage.getItem(scopedKey(key)),
    setItem: (key: string, value: string) =>
      storage.setItem(scopedKey(key), value),
    removeItem: (key: string) => storage.removeItem(scopedKey(key)),
  };
  Object.defineProperty(win, "sessionStorage", {
    configurable: true,
    value: new Proxy(storage, {
      get(target, name) {
        if (Object.hasOwn(methods, name))
          return methods[name as keyof typeof methods];
        const value = Reflect.get(target, name, target);
        return typeof value === "function" ? value.bind(target) : value;
      },
    }),
  });

  restrictViewerAutofocus(win);
  const clipboard = win.navigator.clipboard;
  if (!clipboard) return;
  let focusEpoch = 0;
  win.addEventListener?.("blur", () => {
    focusEpoch++;
  });
  const stillFocused = (epoch: number) =>
    epoch === focusEpoch && viewerHasFocus(win);
  const checkFocus = (epoch: number) => {
    if (!stillFocused(epoch)) {
      // Selkies queues permission errors for the next focus. A background
      // transfer belongs to the old focus and must never replay in that queue.
      throw new DOMException("Viewer lost focus", "AbortError");
    }
  };
  for (const method of ["read", "readText", "write", "writeText"] as const) {
    const original = clipboard[method];
    if (!original) continue;
    Object.defineProperty(clipboard, method, {
      configurable: true,
      value: async (...args: unknown[]) => {
        const epoch = focusEpoch;
        checkFocus(epoch);
        if (method === "write") {
          try {
            // Authorize the native write after the viewer's incoming chunks arrive.
            for (const item of args[0] as ClipboardItem[]) {
              await Promise.all(item.types.map((type) => item.getType(type)));
            }
            if (stillFocused(epoch))
              await Reflect.apply(original, clipboard, args);
          } catch (error) {
            if (stillFocused(epoch)) throw error;
          }
          // A discarded write has no effect. Rejecting here would make the
          // Selkies shortcut refocus this viewer and retry via execCommand.
          return;
        }
        const result = await Reflect.apply(original, clipboard, args);
        if (method === "read" || method === "readText") checkFocus(epoch);
        return result;
      },
    });
  }
}

function restrictViewerAutofocus(win: Window) {
  const frame = win.frameElement;
  const elements = (win as Window & typeof globalThis).HTMLElement?.prototype;
  if (!frame || !elements) return;
  const originalFocus = elements.focus;
  elements.focus = function (options?: FocusOptions) {
    // Selkies can focus its keyboard input when setting up the stream.
    // In a workbench this may not steal focus from the host or a sibling.
    const event = win.event;
    const clicked =
      event?.isTrusted &&
      /^(pointerdown|mousedown|click|touchstart)$/.test(event.type);
    if (
      !frame.hasAttribute("data-workbench-pane") ||
      clicked ||
      viewerHasFocus(win)
    ) {
      originalFocus.call(this, options);
    }
  };
}

export function viewerHasFocus(win: Window): boolean {
  try {
    return (
      win.document.hasFocus() &&
      (win.parent === win ||
        win.parent.document.activeElement === win.frameElement)
    );
  } catch {
    return false;
  }
}
