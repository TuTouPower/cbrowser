import { beforeEach, expect, it, vi } from "vitest";
import {
  render,
  screen,
  fireEvent,
  within,
  waitFor,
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
import { defaultLayout, geometry } from "./workbench_layout";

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

it("stages searchable choices, enforces 1–6, retains selection when filtering and cancels cleanly", () => {
  const apply = vi.fn();
  render(
    <I18nProvider>
      <WindowPicker selected={[]} profiles={profiles} onApply={apply} />
    </I18nProvider>,
  );
  fireEvent.click(screen.getByTestId("wb-picker"));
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

it("browses all 32 row/column presets without applying, edits a draft and restores trigger focus", async () => {
  const apply = vi.fn();
  render(
    <I18nProvider>
      <LayoutPicker
        ids={members}
        layout={defaultLayout(members)}
        names={new Map(members.map((id) => [id, id]))}
        onApply={apply}
      />
    </I18nProvider>,
  );
  const trigger = screen.getByTestId("wb-layout");
  fireEvent.click(trigger);
  expect(
    screen.getByRole("button", { name: "3 above · 3 below" }),
  ).toHaveAttribute("aria-pressed", "true");
  fireEvent.click(screen.getByRole("button", { name: "More layouts" }));
  expect(
    within(screen.getByRole("dialog")).getAllByTestId("wb-preset"),
  ).toHaveLength(32);
  fireEvent.click(screen.getByRole("button", { name: "By column" }));
  expect(
    within(screen.getByRole("dialog")).getAllByTestId("wb-preset"),
  ).toHaveLength(32);
  expect(
    screen.getByRole("button", { name: "2 left · 4 right" }),
  ).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Custom layout" }));
  fireEvent.click(screen.getByRole("button", { name: "Swap" }));
  const divider = screen.getAllByRole("separator")[0]!;
  expect(divider).toHaveAttribute("aria-valuenow", "50");
  fireEvent.keyDown(divider, { key: "ArrowDown" });
  expect(divider).toHaveAttribute("aria-valuenow", "55");
  expect(apply).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
  await waitFor(() => expect(trigger).toHaveFocus());
  expect(apply).not.toHaveBeenCalled();
  fireEvent.click(trigger);
  fireEvent.click(screen.getByRole("button", { name: "Custom layout" }));
  fireEvent.click(screen.getByRole("button", { name: "Swap" }));
  fireEvent.click(screen.getByRole("button", { name: "Apply" }));
  expect(geometry(apply.mock.calls[0]![0]).panes.get("A")).toEqual(
    geometry(defaultLayout(members)).panes.get("B"),
  );
});

it("persists membership, activates the next surviving neighbor and repairs invalid stored geometry", () => {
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
