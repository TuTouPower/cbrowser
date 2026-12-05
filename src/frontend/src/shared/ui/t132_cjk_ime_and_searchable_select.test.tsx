/**
 * t132 TDD contract suite:
 * - AC-001: `SearchableSelect` keeps DOM focus strictly on the search `<input>`
 *   when the currently selected option unmounts due to filtering, when options
 *   re-render, or when the pointer moves across options; supports `ArrowDown`/`ArrowUp`
 *   virtual highlight (`aria-activedescendant`) + `Enter` commit, `Escape` close +
 *   focus restoration to trigger, and `onOptionSelect` on re-picking current value.
 * - AC-002: `SearchField` & `SearchableSelect` buffer CJK IME composition
 *   (`compositionstart` -> composing `change`/`input` -> `compositionend`), showing
 *   live Pinyin pre-edit text in `<input>` without prematurely filtering options
 *   or emitting premature `onChange` to URL/API state, then immediately committing
 *   on `compositionend` (and syncing external controlled resets when not composing).
 * - AC-003: While IME composition is active (`isComposing` or `keyCode === 229`),
 *   `Enter`, `ArrowDown`/`ArrowUp`, `Escape`, `Home`/`End` never commit options,
 *   steal focus, or close popovers across `SearchableSelect`, `SearchField`,
 *   `MoveGroupMenu`, and `TimezoneCombobox`.
 */

import { beforeAll, describe, expect, it, vi } from "vitest";
import "@testing-library/jest-dom/vitest";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { createMemoryRouter, RouterProvider, useSearchParams } from "react-router";
import { I18nProvider } from "../../i18n";
import { ThemeProvider } from "../../theme";
import { Dialog } from "./Dialog";
import { Input, SearchField } from "./Input";
import { SearchableSelect } from "./SearchableSelect";
import type { SelectOption } from "./Select";
import { MoveGroupMenu } from "../../features/profiles/MoveGroupMenu";
import { TimezoneCombobox } from "../../features/profiles/TimezoneCombobox";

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
  if (typeof Element.prototype.hasPointerCapture !== "function") {
    Element.prototype.hasPointerCapture = () => false;
    Element.prototype.releasePointerCapture = () => undefined;
  }
});

const PROXY_OPTIONS: SelectOption[] = [
  { value: "__direct__", label: "直连（不使用代理）" },
  {
    value: "prx-jp-1",
    label: "🇯🇵 日本实验性 IEPL 专线 1",
    suffix: <span>46ms</span>,
    suffixTitle: "46ms",
  },
  {
    value: "prx-jp-2",
    label: "🇯🇵 日本东京住宅 2",
    suffix: <span>68ms</span>,
    suffixTitle: "68ms",
  },
  {
    value: "prx-us-1",
    label: "🇺🇸 美国洛杉矶 1",
    suffix: <span>130ms</span>,
    suffixTitle: "130ms",
  },
];

function dispatchComposingInput(input: HTMLInputElement, nextValue: string) {
  act(() => {
    const setter = Object.getOwnPropertyDescriptor(
      window.HTMLInputElement.prototype,
      "value",
    )?.set;
    setter?.call(input, nextValue);
    const ev = new Event("input", { bubbles: true });
    Object.defineProperty(ev, "isComposing", { value: true });
    input.dispatchEvent(ev);
  });
}

function dispatchComposingKeyDown(
  input: HTMLElement,
  key: string,
  useKeyCode229 = false,
) {
  let result = true;
  act(() => {
    const ev = new KeyboardEvent("keydown", {
      key,
      bubbles: true,
      cancelable: true,
    });
    if (useKeyCode229) {
      Object.defineProperty(ev, "keyCode", { value: 229 });
    } else {
      Object.defineProperty(ev, "isComposing", { value: true });
    }
    result = input.dispatchEvent(ev);
  });
  return result;
}

describe("t132 SearchableSelect combobox focus stability and CJK IME composition", () => {
  it("AC-001 & AC-002: keeps focus strictly on search input with zero blur when selected '直连' unmounts or during full WeChat Chinese IME composition ('r' -> 'riben' -> '日本')", async () => {
    const onValueChange = vi.fn();
    render(
      <SearchableSelect
        value="__direct__"
        onValueChange={onValueChange}
        options={PROXY_OPTIONS}
        ariaLabel="代理"
        searchPlaceholder="搜索代理..."
        noResultsLabel="没有匹配的代理"
      />,
    );

    const trigger = screen.getByRole("combobox");
    const pointerDownPrevented = !fireEvent.pointerDown(trigger, {
      button: 0,
      ctrlKey: false,
    });
    expect(pointerDownPrevented).toBe(true);
    fireEvent.click(trigger);
    const search = (await screen.findByPlaceholderText(
      "搜索代理...",
    )) as HTMLInputElement;
    await waitFor(() => expect(document.activeElement).toBe(search));

    let blurCount = 0;
    search.addEventListener("blur", () => {
      blurCount += 1;
    });

    // Begin Chinese IME composition: type 'r' -> 'ri' -> 'riben'
    fireEvent.compositionStart(search);
    dispatchComposingInput(search, "r");
    await new Promise((r) => setTimeout(r, 25));

    // Must NEVER blur or lose focus to listbox! And must NOT hide Chinese options during Pinyin pre-edit!
    expect(blurCount).toBe(0);
    expect(document.activeElement).toBe(search);
    expect(search.value).toBe("r");
    expect(
      screen.getByRole("option", { name: "🇯🇵 日本实验性 IEPL 专线 1" }),
    ).toBeInTheDocument();

    dispatchComposingInput(search, "riben");
    expect(blurCount).toBe(0);
    expect(document.activeElement).toBe(search);
    expect(search.value).toBe("riben");
    // Pre-edit "riben" still keeps full candidate list visible (no empty flash!)
    expect(
      screen.getByRole("option", { name: "🇯🇵 日本实验性 IEPL 专线 1" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("option", { name: "🇺🇸 美国洛杉矶 1" }),
    ).toBeInTheDocument();

    // Commit Chinese candidate "日本" via compositionEnd
    const setter = Object.getOwnPropertyDescriptor(
      window.HTMLInputElement.prototype,
      "value",
    )?.set;
    setter?.call(search, "日本");
    fireEvent.compositionEnd(search, { data: "日本" });
    fireEvent.input(search, { target: { value: "日本" } });

    expect(blurCount).toBe(0);
    expect(document.activeElement).toBe(search);
    expect(
      screen.queryByRole("option", { name: "直连（不使用代理）" }),
    ).toBeNull();
    expect(
      screen.queryByRole("option", { name: "🇺🇸 美国洛杉矶 1" }),
    ).toBeNull();
    expect(
      screen.getByRole("option", { name: "🇯🇵 日本实验性 IEPL 专线 1" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("option", { name: "🇯🇵 日本东京住宅 2" }),
    ).toBeInTheDocument();

    // Hovering over options never steals DOM focus from search input
    const secondJp = screen.getByRole("option", { name: "🇯🇵 日本东京住宅 2" });
    fireEvent.pointerMove(secondJp);
    fireEvent.mouseEnter(secondJp);
    expect(blurCount).toBe(0);
    expect(document.activeElement).toBe(search);

    // ArrowDown moves virtual highlight to second match while keeping focus on search input; Enter commits it
    fireEvent.keyDown(search, { key: "ArrowUp" }); // clamp to index 0
    fireEvent.keyDown(search, { key: "ArrowDown" }); // move to index 1 (prx-jp-2)
    expect(document.activeElement).toBe(search);
    expect(search.getAttribute("aria-activedescendant")).toBe(secondJp.id);
    fireEvent.keyDown(search, { key: "Enter" });
    expect(onValueChange).toHaveBeenCalledWith("prx-jp-2");
    expect(screen.queryByRole("listbox")).toBeNull();
  });

  it("AC-003: ignores Enter, ArrowDown, ArrowUp, and Escape while IME is composing (isComposing or keyCode 229) in SearchableSelect", async () => {
    const onValueChange = vi.fn();
    render(
      <SearchableSelect
        value="__direct__"
        onValueChange={onValueChange}
        options={PROXY_OPTIONS}
        ariaLabel="代理"
        searchPlaceholder="搜索代理..."
        noResultsLabel="没有匹配的代理"
      />,
    );

    fireEvent.click(screen.getByRole("combobox"));
    const search = (await screen.findByPlaceholderText(
      "搜索代理...",
    )) as HTMLInputElement;
    await waitFor(() => expect(document.activeElement).toBe(search));

    fireEvent.compositionStart(search);
    dispatchComposingInput(search, "ri");
    dispatchComposingKeyDown(search, "ArrowDown");
    dispatchComposingKeyDown(search, "Enter");
    dispatchComposingKeyDown(search, "Escape");
    dispatchComposingKeyDown(search, "Enter", true); // keyCode 229 fallback
    dispatchComposingKeyDown(search, "Escape", true); // keyCode 229 fallback

    expect(onValueChange).not.toHaveBeenCalled();
    expect(screen.getByRole("listbox")).toBeInTheDocument();
    expect(document.activeElement).toBe(search);

    // After composition ends, Escape cleanly closes the listbox and restores focus to trigger
    fireEvent.compositionEnd(search, { data: "" });
    fireEvent.keyDown(search, { key: "Escape" });
    expect(screen.queryByRole("listbox")).toBeNull();
    expect(document.activeElement).toBe(screen.getByRole("combobox"));
  });

  it("AC-002: controlled SearchField buffers IME pre-edit without firing external onChange until compositionEnd, and syncs external reset", () => {
    const committed: string[] = [];
    function ControlledToolbarHarness() {
      const [q, setQ] = useState("");
      return (
        <div>
          <SearchField
            data-testid="toolbar-search"
            label="搜索"
            value={q}
            onChange={(e) => {
              committed.push(e.target.value);
              setQ(e.target.value);
            }}
          />
          <button
            type="button"
            data-testid="clear-btn"
            onClick={() => setQ("")}
          >
            清空
          </button>
        </div>
      );
    }

    render(<ControlledToolbarHarness />);
    const input = screen.getByTestId("toolbar-search") as HTMLInputElement;

    fireEvent.compositionStart(input);
    dispatchComposingInput(input, "d");
    dispatchComposingInput(input, "dongjing");
    expect(input.value).toBe("dongjing");
    expect(committed).toEqual([]);

    const setter = Object.getOwnPropertyDescriptor(
      window.HTMLInputElement.prototype,
      "value",
    )?.set;
    setter?.call(input, "东京");
    fireEvent.compositionEnd(input, { data: "东京" });
    expect(input.value).toBe("东京");
    expect(committed).toEqual(["东京"]);

    // External clear button resets displayed input cleanly
    fireEvent.click(screen.getByTestId("clear-btn"));
    expect(input.value).toBe("");
  });

  it("AC-003: MoveGroupMenu does not hijack Enter, ArrowDown, or Escape during IME composition", async () => {
    const onMove = vi.fn();
    render(
      <I18nProvider>
        <ThemeProvider>
          <MoveGroupMenu
            groups={[
              { id: "g1", name: "日本运营组" },
              { id: "g2", name: "北美测试组" },
            ]}
            pending={false}
            onMove={onMove}
          />
        </ThemeProvider>
      </I18nProvider>,
    );

    fireEvent.click(screen.getByTestId("env-batch-move"));
    const groupSearch = (await screen.findByRole("searchbox")) as HTMLInputElement;
    groupSearch.focus();
    fireEvent.compositionStart(groupSearch);
    dispatchComposingInput(groupSearch, "riben");
    dispatchComposingKeyDown(groupSearch, "ArrowDown");
    dispatchComposingKeyDown(groupSearch, "Enter");
    dispatchComposingKeyDown(groupSearch, "Escape");
    expect(document.activeElement).toBe(groupSearch);
    expect(onMove).not.toHaveBeenCalled();
    expect(screen.getByTestId("env-move-menu")).toBeInTheDocument();

    // Commit composition "日本" -> filters to 日本运营组, then non-composing Enter commits it
    const setter = Object.getOwnPropertyDescriptor(
      window.HTMLInputElement.prototype,
      "value",
    )?.set;
    setter?.call(groupSearch, "日本");
    fireEvent.compositionEnd(groupSearch, { data: "日本" });
    fireEvent.keyDown(groupSearch, { key: "Enter" });
    expect(onMove).toHaveBeenCalledWith("g1");
  });

  it("AC-003: TimezoneCombobox does not hijack Enter, ArrowDown, or Escape during IME composition", async () => {
    const onTzChange = vi.fn();
    render(
      <I18nProvider>
        <TimezoneCombobox
          testId="tz-box"
          ariaLabel="Timezone"
          value={null}
          onValueChange={onTzChange}
        />
      </I18nProvider>,
    );

    const tzInput = screen.getByTestId("tz-box") as HTMLInputElement;
    act(() => {
      tzInput.focus();
    });
    expect(await screen.findByRole("listbox")).toBeInTheDocument();
    // Legacy keyCode=229 guard even before compositionStart
    dispatchComposingKeyDown(tzInput, "Escape", true);
    expect(screen.getByRole("listbox")).toBeInTheDocument();

    fireEvent.compositionStart(tzInput);
    const initialActiveDescendant = tzInput.getAttribute("aria-activedescendant");
    expect(initialActiveDescendant).toBeTruthy();
    dispatchComposingKeyDown(tzInput, "ArrowDown");
    dispatchComposingKeyDown(tzInput, "ArrowUp");
    dispatchComposingKeyDown(tzInput, "Home");
    dispatchComposingKeyDown(tzInput, "End");
    dispatchComposingKeyDown(tzInput, "Enter");
    dispatchComposingKeyDown(tzInput, "Escape");
    expect(tzInput.getAttribute("aria-activedescendant")).toBe(
      initialActiveDescendant,
    );
    expect(onTzChange).not.toHaveBeenCalled();
    expect(screen.getByRole("listbox")).toBeInTheDocument();

    // After compositionEnd, Escape closes TimezoneCombobox cleanly
    fireEvent.compositionEnd(tzInput, { data: "" });
    fireEvent.keyDown(tzInput, { key: "Escape" });
    expect(screen.queryByRole("listbox")).toBeNull();
  });

  it("AC-002 (t132_gen_f001): RouterProvider startTransition URL SearchField preserves rapid typing, mid-string caret insertion, IME commit + continuation, and SyntheticEvent prototype", async () => {
    const protoChecks: boolean[] = [];
    function RouterUrlSearchHarness() {
      const [params, setParams] = useSearchParams();
      const q = params.get("q") ?? "";
      return (
        <div>
          <SearchField
            data-testid="url-search"
            label="搜索"
            value={q}
            onChange={(e) => {
              protoChecks.push(
                typeof e.preventDefault === "function" &&
                  typeof e.stopPropagation === "function",
              );
              const next = new URLSearchParams(params);
              if (e.target.value) next.set("q", e.target.value);
              else next.delete("q");
              setParams(next, { replace: true });
            }}
          />
          <output data-testid="url-q">{q}</output>
          <button
            type="button"
            data-testid="url-clear"
            onClick={() => setParams(new URLSearchParams(), { replace: true })}
          >
            重置
          </button>
        </div>
      );
    }

    const router = createMemoryRouter([
      { path: "/", element: <RouterUrlSearchHarness /> },
    ]);
    render(<RouterProvider router={router} />);
    const input = screen.getByTestId("url-search") as HTMLInputElement;

    // 1. Rapid sequential typing "tokyo"
    for (const partial of ["t", "to", "tok", "toky", "tokyo"]) {
      fireEvent.change(input, { target: { value: partial } });
    }
    expect(input.value).toBe("tokyo");
    await waitFor(() =>
      expect(screen.getByTestId("url-q")).toHaveTextContent("tokyo"),
    );

    // 2. External reset + mid-string insertion ("ac" -> "a|c" -> "axc" -> "axyc")
    fireEvent.click(screen.getByTestId("url-clear"));
    await waitFor(() => expect(input.value).toBe(""));
    fireEvent.change(input, { target: { value: "ac" } });
    await waitFor(() =>
      expect(screen.getByTestId("url-q")).toHaveTextContent("ac"),
    );
    input.setSelectionRange(1, 1);
    fireEvent.change(input, { target: { value: "axc" } });
    expect(input.value).toBe("axc");
    fireEvent.change(input, { target: { value: "axyc" } });
    expect(input.value).toBe("axyc");
    await waitFor(() =>
      expect(screen.getByTestId("url-q")).toHaveTextContent("axyc"),
    );

    // 3. Chinese IME commit followed immediately by typing "1" before TransitionLane settles
    fireEvent.click(screen.getByTestId("url-clear"));
    await waitFor(() => expect(input.value).toBe(""));
    fireEvent.compositionStart(input);
    dispatchComposingInput(input, "dongjing");
    const setter = Object.getOwnPropertyDescriptor(
      window.HTMLInputElement.prototype,
      "value",
    )?.set;
    setter?.call(input, "东京");
    fireEvent.compositionEnd(input, { data: "东京" });
    expect(input.value).toBe("东京");
    fireEvent.change(input, { target: { value: "东京1" } });
    expect(input.value).toBe("东京1");
    await waitFor(() =>
      expect(screen.getByTestId("url-q")).toHaveTextContent("东京1"),
    );
    expect(protoChecks.length).toBeGreaterThan(0);
    expect(protoChecks.every(Boolean)).toBe(true);
  });

  it("AC-001 (t132_gen_f002 & t132_gen_f004): SearchableSelect closes on second trigger click, preserves outside input focus on dismiss, resets mouseUp flag, and keeps activeIndex across parent re-renders", async () => {
    const onValueChange = vi.fn();
    function ParentHarness() {
      const [tick, setTick] = useState(0);
      return (
        <div>
          <Input data-testid="outside-input" label="名称" />
          <button
            type="button"
            data-testid="rerender-btn"
            onClick={() => setTick((n) => n + 1)}
          >
            tick:{tick}
          </button>
          <SearchableSelect
            value="__direct__"
            onValueChange={onValueChange}
            options={PROXY_OPTIONS.map((opt) => ({ ...opt }))}
            ariaLabel="代理"
            searchPlaceholder="搜索代理..."
            noResultsLabel="没有匹配的代理"
          />
        </div>
      );
    }

    const { rerender } = render(<ParentHarness />);
    const trigger = screen.getByRole("combobox");

    // 1. First pointerDown+click opens; second pointerDown+click closes cleanly (never reopens!)
    fireEvent.pointerDown(trigger, { button: 0, ctrlKey: false });
    fireEvent.click(trigger);
    expect(await screen.findByRole("listbox")).toBeInTheDocument();
    fireEvent.pointerDown(trigger, { button: 0, ctrlKey: false });
    fireEvent.click(trigger);
    expect(screen.queryByRole("listbox")).toBeNull();

    // 2. Reopen, ArrowDown twice -> parent re-renders with fresh options array -> activeIndex stays on index 2!
    fireEvent.click(trigger);
    const search = await screen.findByPlaceholderText("搜索代理...");
    await waitFor(() => expect(document.activeElement).toBe(search));
    fireEvent.keyDown(search, { key: "ArrowDown" });
    fireEvent.keyDown(search, { key: "ArrowDown" });
    const thirdOptId = screen.getByRole("option", {
      name: "🇯🇵 日本东京住宅 2",
    }).id;
    expect(search).toHaveAttribute("aria-activedescendant", thirdOptId);

    rerender(<ParentHarness />);
    expect(search).toHaveAttribute("aria-activedescendant", thirdOptId);

    // 3. Mouse pointerDown + pointerUp commits prx-jp-2; subsequent reopen + synthetic .click() is NOT swallowed
    const thirdOpt = screen.getByRole("option", { name: "🇯🇵 日本东京住宅 2" });
    fireEvent.pointerDown(thirdOpt, { pointerType: "mouse", button: 0 });
    fireEvent.pointerUp(thirdOpt, { pointerType: "mouse", button: 0 });
    expect(onValueChange).toHaveBeenCalledWith("prx-jp-2");
    expect(screen.queryByRole("listbox")).toBeNull();

    fireEvent.click(trigger);
    const usOpt = await screen.findByRole("option", {
      name: "🇺🇸 美国洛杉矶 1",
    });
    fireEvent.click(usOpt);
    expect(onValueChange).toHaveBeenCalledWith("prx-us-1");

    // 4. Outside pointer interaction onto <Input> closes dropdown WITHOUT stealing focus back to trigger
    fireEvent.click(trigger);
    await screen.findByRole("listbox");
    await new Promise((r) => setTimeout(r, 10));
    const outsideInput = screen.getByTestId("outside-input");
    fireEvent.pointerDown(outsideInput, { button: 0 });
    act(() => {
      outsideInput.focus();
    });
    fireEvent.click(outsideInput);
    await waitFor(() => expect(screen.queryByRole("listbox")).toBeNull());
    await new Promise((r) => setTimeout(r, 10));
    expect(document.activeElement).toBe(outsideInput);
  });

  it("AC-003 (t132_gen_f003): Dialog does not close on Escape during IME composition when TimezoneCombobox list is closed or when typing in plain Input", async () => {
    function DialogHarness() {
      const [open, setOpen] = useState(true);
      return (
        <I18nProvider>
          <Dialog
            open={open}
            onOpenChange={setOpen}
            title="编辑环境"
            trigger={<button type="button">open</button>}
          >
            <Input data-testid="dlg-name" label="名称" />
            <TimezoneCombobox
              testId="dlg-tz"
              ariaLabel="Timezone"
              value={null}
              onValueChange={() => undefined}
            />
          </Dialog>
        </I18nProvider>
      );
    }

    render(<DialogHarness />);
    const tzInput = (await screen.findByTestId("dlg-tz")) as HTMLInputElement;
    act(() => {
      tzInput.focus();
    });
    expect(await screen.findByRole("listbox")).toBeInTheDocument();

    // Close TimezoneCombobox's own popover via non-composing Escape while keeping focus in tzInput
    fireEvent.keyDown(tzInput, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("listbox")).toBeNull());
    expect(screen.getByRole("dialog")).toBeInTheDocument();

    // Now start IME composition while TimezoneCombobox list is closed: Escape must NOT close Dialog!
    fireEvent.compositionStart(tzInput);
    dispatchComposingKeyDown(tzInput, "Escape");
    dispatchComposingKeyDown(tzInput, "Escape", true);
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    fireEvent.compositionEnd(tzInput, { data: "" });

    // Plain <Input> inside Dialog during IME composition also guards Escape
    const nameInput = screen.getByTestId("dlg-name") as HTMLInputElement;
    act(() => {
      nameInput.focus();
    });
    fireEvent.compositionStart(nameInput);
    dispatchComposingKeyDown(nameInput, "Escape");
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    fireEvent.compositionEnd(nameInput, { data: "" });

    // Non-composing Escape when no inner popover is open cleanly closes Dialog
    fireEvent.keyDown(nameInput, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  });
});
