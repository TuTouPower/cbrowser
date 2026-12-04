import { beforeAll, beforeEach, expect, it, vi } from "vitest";
import {
  render,
  screen,
  fireEvent,
  within,
} from "@testing-library/react";
import "@testing-library/jest-dom/vitest";
import { I18nProvider } from "../../i18n";
import type { ProfileCollectionItem } from "../../shared/api/types";
import { LayoutPicker } from "./layout_picker";
import { WindowPicker } from "./window_picker";
import {
  chooseWindows,
  lastSessionPath,
  readWorkbench,
  rememberWorkbench,
} from "./workbench_state";
import { defaultLayout, geometry, resizeSplit } from "./workbench_layout";

beforeAll(() => {
  if (!window.ResizeObserver) {
    vi.stubGlobal(
      "ResizeObserver",
      class {
        observe() {}
        unobserve() {}
        disconnect() {}
      },
    );
  }
});

beforeEach(() => {
  localStorage.setItem("cbrowser.locale", "en");
  sessionStorage.clear();
});
const members = ["A", "B", "C", "D", "E", "F"];
const profiles = [...members, "G"].map(
  (id) =>
    ({
      id,
      name: id,
      runtime: { observed_state: "running" },
    }) as ProfileCollectionItem,
);

it("stages searchable choices in an anchored Popover, enforces 1–6, retains selection when filtering and cancels cleanly", () => {
  const apply = vi.fn();
  render(
    <I18nProvider>
      <WindowPicker selected={[]} profiles={profiles} onApply={apply} />
    </I18nProvider>,
  );
  fireEvent.click(screen.getByTestId("wb-picker"));
  expect(screen.getByTestId("wb-picker-popover")).toBeInTheDocument();
  expect(screen.getByTestId("wb-open")).toBeDisabled();
  for (const id of members)
    fireEvent.click(screen.getByRole("checkbox", { name: id }));
  expect(screen.getByRole("checkbox", { name: "G" })).toBeDisabled();
  fireEvent.change(screen.getByRole("searchbox"), { target: { value: "D" } });
  expect(screen.getAllByRole("checkbox")).toHaveLength(1);
  expect(screen.getByRole("checkbox", { name: "D" })).toBeChecked();
  fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
  expect(apply).not.toHaveBeenCalled();
  fireEvent.click(screen.getByTestId("wb-picker"));
  fireEvent.click(screen.getByRole("checkbox", { name: "G" }));
  fireEvent.click(screen.getByTestId("wb-open"));
  expect(apply).toHaveBeenCalledWith(["G"]);
});

// t121 AC-007 contract change: replaces the modal Dialog + `Custom layout` draft editor
// assertions. LayoutPicker is now an anchored Popover offering common presets, 32 row/column
// arrangements, and instant `Restore default` without any modal draft editor (live split
// dividers and drag-docking live directly on the stage and are covered in workbench_unified_ux.test.tsx).
it("browses common and all 32 row/column presets in an anchored Popover, restores equal default, and removes modal Custom layout editor (t121 AC-007)", () => {
  const apply = vi.fn();
  const skewed = resizeSplit(defaultLayout(members), "", 0.7);
  render(
    <I18nProvider>
      <LayoutPicker
        ids={members}
        layout={skewed}
        names={new Map(members.map((id) => [id, id]))}
        onApply={apply}
      />
    </I18nProvider>,
  );
  const trigger = screen.getByTestId("wb-layout");
  fireEvent.click(trigger);
  const popover = screen.getByTestId("wb-layout-popover");
  expect(within(popover).queryByText("Custom layout")).toBeNull();

  fireEvent.click(within(popover).getByRole("button", { name: "More layouts" }));
  expect(within(popover).getAllByTestId("wb-preset")).toHaveLength(32);
  fireEvent.click(within(popover).getByRole("button", { name: "By column" }));
  expect(within(popover).getAllByTestId("wb-preset")).toHaveLength(32);
  expect(
    within(popover).getByRole("button", { name: "2 left · 4 right" }),
  ).toBeInTheDocument();

  fireEvent.click(within(popover).getByTestId("wb-layout-default"));
  expect(apply).toHaveBeenCalledWith(defaultLayout(members));
});

it("persists membership, normalizes 1-window lastSessionPath to single route, activates next surviving neighbor and repairs invalid stored geometry", () => {
  const saved = chooseWindows(null, members)!;
  saved.active = "D";
  rememberWorkbench(saved);
  expect(readWorkbench()).toEqual(saved);
  expect(lastSessionPath()).toBe("/session?view=split");
  expect(chooseWindows(saved, ["A", "C", "F"])?.active).toBe("F");
  expect(chooseWindows(saved, ["A", "C"])?.active).toBe("C");
  const replacement = chooseWindows(saved, ["A", "B", "C", "E", "F", "G"])!;
  expect(geometry(replacement.layout).panes.get("G")).toEqual(
    geometry(saved.layout).panes.get("D"),
  );
  sessionStorage.setItem(
    "cbrowser.workbench",
    JSON.stringify({ ...saved, layout: "unknown" }),
  );
  expect(readWorkbench()?.layout).toEqual(defaultLayout(members));
  const two = {
    ids: ["A", "B"],
    active: "A",
    layout: { axis: "x", first: "A", second: "B", ratio: 1e-100 },
  };
  sessionStorage.setItem("cbrowser.workbench", JSON.stringify(two));
  expect(readWorkbench()?.layout).toEqual(defaultLayout(two.ids));

  // Single-pane workbench state normalizes lastSessionPath to `/session/:id` (t121 AC-001)
  rememberWorkbench(chooseWindows(null, ["only-one"]));
  expect(lastSessionPath()).toBe("/session/only-one");

  rememberWorkbench(null, "single");
  expect(lastSessionPath()).toBe("/session/single");
  rememberWorkbench(null);
  expect(lastSessionPath()).toBe("/session");
});

it("keeps a checked runtime visible for deselection after it disappears from the collection", () => {
  const apply = vi.fn();
  const renderPicker = (items: ProfileCollectionItem[]) => (
    <I18nProvider>
      <WindowPicker profiles={items} selected={[]} onApply={apply} />
    </I18nProvider>
  );
  const view = render(renderPicker(profiles));
  fireEvent.click(screen.getByTestId("wb-picker"));
  fireEvent.click(screen.getByRole("checkbox", { name: "A" }));
  view.rerender(renderPicker(profiles.slice(1)));
  const removed = screen.getByRole("checkbox", { name: /unavailable/i });
  expect(removed).toBeChecked();
  fireEvent.click(removed);
  expect(screen.getByTestId("wb-open")).toBeDisabled();
  expect(apply).not.toHaveBeenCalled();
});
