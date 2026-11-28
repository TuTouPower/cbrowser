import { describe, expect, it } from "vitest";
import {
  arrangements,
  buildLayout,
  defaultLayout,
  geometry,
  moveWindow,
  resizeSplit,
  validLayout,
  type Layout,
  type Rect,
} from "./workbench_layout";

const ids = ["A", "B", "C", "D", "E", "F"];
function check(layout: Layout, members: string[]) {
  expect(validLayout(layout, members)).toBe(true);
  const rects = [...geometry(layout).panes.values()];
  expect(rects.reduce((sum, r) => sum + r.w * r.h, 0)).toBeCloseTo(1);
  rects.forEach((a, i) => {
    expect(Math.min(a.w, a.h)).toBeGreaterThan(0);
    expect(a.x + a.w).toBeLessThanOrEqual(1.000001);
    expect(a.y + a.h).toBeLessThanOrEqual(1.000001);
    for (const b of rects.slice(i + 1)) {
      const overlap = (start: "x" | "y", size: "w" | "h") =>
        Math.min(a[start] + a[size], b[start] + b[size]) -
        Math.max(a[start], b[start]);
      expect(Math.min(overlap("x", "w"), overlap("y", "h"))).toBeLessThan(
        0.000001,
      );
    }
  });
}
describe("workbench layouts", () => {
  it("covers every ordered composition in both directions and all defaults", () => {
    for (let count = 1; count <= 6; count++) {
      const members = ids.slice(0, count);
      const parts = arrangements(count);
      expect(new Set(parts.map((group) => group.join(","))).size).toBe(
        2 ** (count - 1),
      );
      for (const groups of parts) {
        expect(groups.reduce((a, b) => a + b)).toBe(count);
        for (const axis of ["x", "y"] as const)
          check(buildLayout(members, axis, groups), members);
      }
      check(defaultLayout(members), members);
    }
  });
  it("matches the geometry and reading order on five-window cards", () => {
    const members = ids.slice(0, 5);
    const rows = geometry(buildLayout(members, "y", [3, 2])).panes;
    expect(rows.get("D")).toEqual({ x: 0, y: 0.5, w: 0.5, h: 0.5 });
    const cols = geometry(buildLayout(members, "x", [2, 3])).panes;
    expect(cols.get("C")).toMatchObject({ x: 0.5, y: 0, w: 0.5 });
    expect(cols.get("C")!.h).toBeCloseTo(1 / 3);
  });
  it("conserves area and membership for every swap and side insertion", () => {
    for (let count = 1; count <= 6; count++) {
      const members = ids.slice(0, count);
      const root = defaultLayout(members);
      for (const a of members)
        for (const b of members) {
          for (const side of [
            "center",
            "left",
            "right",
            "top",
            "bottom",
          ] as const) {
            const moved = moveWindow(root, a, b, side);
            check(moved, members);
            if (a === b) expect(moved).toBe(root);
            if (side === "center") {
              expect(geometry(moved).panes.get(a)).toEqual(
                geometry(root).panes.get(b),
              );
            }
          }
        }
    }
  });
  it("resizes only the requested split and bounds ratios", () => {
    const root = buildLayout(ids, "x", [1, 5]);
    const resized = resizeSplit(root, "", 0.6);
    const outer = geometry(resized).panes.get("A") as Rect;
    expect(outer.w).toBeCloseTo(0.6);
    check(resizeSplit(resized, "1", -10), ids);
    expect(geometry(resizeSplit(resized, "1", 0.75)).panes.get("A")).toEqual(
      outer,
    );
    expect(validLayout({ ...Object(root), ratio: Infinity }, ids)).toBe(false);
    expect(validLayout(root, ids.slice(1))).toBe(false);
  });
  it("keeps six nested cells selectable even after successive extreme drags", () => {
    let tree = buildLayout(ids, "y", [6]);
    for (const path of ["", "1", "11", "111", "1111"])
      tree = resizeSplit(tree, path, 1);
    for (const r of geometry(tree).panes.values())
      expect(r.w).toBeGreaterThanOrEqual(1 / 12 - 1e-10);
  });
});
