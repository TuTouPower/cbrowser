/** A split owns its local fraction; leaves own positions, never viewer lifetimes. */
export type Axis = "x" | "y";
export type Layout =
  | string
  | { axis: Axis; ratio: number; first: Layout; second: Layout };
export interface Rect {
  x: number;
  y: number;
  w: number;
  h: number;
}
export type DropSide = "center" | "left" | "right" | "top" | "bottom";
export interface Split {
  path: string;
  axis: Axis;
  ratio: number;
  area: Rect;
}
export interface Preset {
  axis: Axis;
  groups: number[];
}

export function arrangements(count: number): number[][] {
  if (count === 0) return [[]];
  return Array.from({ length: count }, (_, i) => i + 1).flatMap((size) =>
    arrangements(count - size).map((rest) => [size, ...rest]),
  );
}

function equalParts(parts: Layout[], axis: Axis): Layout {
  if (parts.length === 0) throw new Error("A layout needs a window");
  if (parts.length === 1) return parts[0]!;
  return {
    axis,
    ratio: 1 / parts.length,
    first: parts[0]!,
    second: equalParts(parts.slice(1), axis),
  };
}

export function buildLayout(
  ids: readonly string[],
  axis: Axis,
  groups: readonly number[],
): Layout {
  let index = 0;
  const bands = groups.map((size) => {
    const leaves = ids.slice(index, index + size);
    index += size;
    return equalParts(leaves, axis === "x" ? "y" : "x");
  });
  return equalParts(bands, axis);
}

export function defaultPreset(n: number): Preset {
  switch (n) {
    case 1:
      return { axis: "y", groups: [1] };
    case 2:
      return { axis: "y", groups: [2] };
    case 3:
      return { axis: "x", groups: [1, 2] };
    case 4:
      return { axis: "y", groups: [2, 2] };
    case 5:
      return { axis: "y", groups: [3, 2] };
    case 6:
      return { axis: "y", groups: [3, 3] };
    default:
      throw new Error("Unsupported window count");
  }
}

export function defaultLayout(ids: readonly string[]): Layout {
  const { axis, groups } = defaultPreset(ids.length);
  return buildLayout(ids, axis, groups);
}

export function commonPresets(n: number): Preset[] {
  const first = defaultPreset(n);
  if (n === 1) return [first];
  const strips: Preset[] = [
    { axis: "y", groups: [n] },
    { axis: "x", groups: [n] },
  ];
  if (n === 2) return strips;
  if (n === 5)
    return [
      first,
      { axis: "y", groups: [2, 3] },
      { axis: "x", groups: [2, 3] },
      { axis: "x", groups: [3, 2] },
    ];
  if (n === 6) return [first, { axis: "x", groups: [3, 3] }, ...strips];
  return [first, ...strips];
}

const UNIT: Rect = { x: 0, y: 0, w: 1, h: 1 };
export function geometry(root: Layout) {
  const panes = new Map<string, Rect>();
  const splits: Split[] = [];
  function visit(node: Layout, area: Rect, path: string) {
    if (typeof node === "string") {
      panes.set(node, area);
      return;
    }
    const { axis, ratio, first, second } = node;
    splits.push({ path, area, axis, ratio });
    const size = axis === "x" ? "w" : "h";
    const offset = area[size] * ratio;
    visit(first, { ...area, [size]: offset }, path + "0");
    visit(
      second,
      { ...area, [axis]: area[axis] + offset, [size]: area[size] - offset },
      path + "1",
    );
  }
  visit(root, UNIT, "");
  return { panes, splits };
}

export function validLayout(
  value: unknown,
  ids: readonly string[],
): value is Layout {
  const remaining = new Set(ids);
  function visit(node: unknown, depth: number): boolean {
    if (typeof node === "string") return remaining.delete(node);
    if (!node || typeof node !== "object" || depth >= ids.length) return false;
    const split = node as Partial<Exclude<Layout, string>>;
    return (
      (split.axis === "x" || split.axis === "y") &&
      typeof split.ratio === "number" &&
      split.ratio > 0 &&
      split.ratio < 1 &&
      visit(split.first, depth + 1) &&
      visit(split.second, depth + 1)
    );
  }
  if (!visit(value, 0) || remaining.size) return false;
  return [...geometry(value as Layout).panes.values()].every(
    ({ w, h }) => Math.min(w, h) >= MIN_SPAN - 1e-9,
  );
}

function mapLeaves(
  node: Layout,
  replace: (id: string) => Layout | null,
): Layout | null {
  if (typeof node === "string") return replace(node);
  const first = mapLeaves(node.first, replace);
  const second = mapLeaves(node.second, replace);
  if (first === null) return second;
  if (second === null) return first;
  return first === node.first && second === node.second
    ? node
    : { ...node, first, second };
}

export function replaceWindowIds(
  layout: Layout,
  replacements: ReadonlyMap<string, string>,
): Layout {
  return mapLeaves(layout, (id) => replacements.get(id) ?? id)!;
}

// Each leaf keeps at least half the width/height of a six-window strip.
const MIN_SPAN = 1 / 12;
function minimumSpan(node: Layout, axis: Axis): number {
  if (typeof node === "string") return MIN_SPAN;
  const a = minimumSpan(node.first, axis),
    b = minimumSpan(node.second, axis);
  return node.axis === axis ? a + b : Math.max(a, b);
}

function fitLayout(node: Layout, width = 1, height = 1): Layout {
  if (typeof node === "string") return node;
  const horizontal = node.axis === "x";
  const span = horizontal ? width : height;
  const min = minimumSpan(node.first, node.axis) / span;
  const max = 1 - minimumSpan(node.second, node.axis) / span;
  const ratio = Math.max(min, Math.min(max, node.ratio));
  const first = fitLayout(
    node.first,
    horizontal ? width * ratio : width,
    horizontal ? height : height * ratio,
  );
  const second = fitLayout(
    node.second,
    horizontal ? width * (1 - ratio) : width,
    horizontal ? height : height * (1 - ratio),
  );
  return { ...node, ratio, first, second };
}

export function moveWindow(
  layout: Layout,
  from: string,
  to: string,
  side: DropSide,
): Layout {
  if (from === to) return layout;
  const panes = geometry(layout).panes;
  if (!panes.has(from) || !panes.has(to)) return layout;
  if (side === "center") {
    return mapLeaves(layout, (id) =>
      id === from ? to : id === to ? from : id,
    )!;
  }
  const without = mapLeaves(layout, (id) => (id === from ? null : id))!;
  const before = side === "left" || side === "top";
  return fitLayout(
    mapLeaves(without, (id) =>
      id !== to
        ? id
        : {
            axis: side === "left" || side === "right" ? "x" : "y",
            ratio: 0.5,
            first: before ? from : to,
            second: before ? to : from,
          },
    )!,
  );
}

export function resizeSplit(root: Layout, path: string, ratio: number): Layout {
  if (!Number.isFinite(ratio)) return root;
  function update(node: Layout, depth: number): Layout {
    if (typeof node === "string") return node;
    if (depth === path.length) return { ...node, ratio };
    const side = path[depth] === "0" ? "first" : "second";
    return { ...node, [side]: update(node[side], depth + 1) };
  }
  return fitLayout(update(root, 0));
}

export function rectStyle(r: Rect) {
  return {
    left: r.x * 100 + "%",
    top: r.y * 100 + "%",
    width: r.w * 100 + "%",
    height: r.h * 100 + "%",
  };
}
