import {
  defaultLayout,
  replaceWindowIds,
  validLayout,
  type Layout,
} from "./workbench_layout";

const STORAGE_KEY = "cbrowser.workbench";
const SINGLE_KEY = "cbrowser.session.target";
export const SPLIT_PATH = "/session?view=split";

export interface Workbench {
  ids: string[];
  active: string;
  layout: Layout;
}

export function chooseWindows(
  previous: Workbench | null,
  selected: string[],
): Workbench | null {
  const ids = previous?.ids.filter((id) => selected.includes(id)) ?? [];
  for (const id of selected) if (id && !ids.includes(id)) ids.push(id);
  if (!ids.length || ids.length > 6) return null;
  if (
    previous &&
    previous.ids.length === ids.length &&
    previous.ids.every((id, i) => id === ids[i])
  )
    return previous;
  const activeIndex = previous ? previous.ids.indexOf(previous.active) : 0;
  const successor = previous?.ids
    .slice(activeIndex)
    .find((id) => ids.includes(id));
  const predecessor = previous?.ids
    .slice(0, activeIndex)
    .reverse()
    .find((id) => ids.includes(id));
  let layout = defaultLayout(ids);
  if (previous && previous.ids.length === ids.length) {
    const removed = previous.ids.filter((id) => !ids.includes(id));
    const added = ids.filter((id) => !previous.ids.includes(id));
    layout = replaceWindowIds(
      previous.layout,
      new Map(removed.map((id, i) => [id, added[i]!])),
    );
  }
  return {
    ids,
    active: successor ?? predecessor ?? ids[0]!,
    layout,
  };
}

export function replaceWorkbenchMember(
  current: Workbench,
  fromId: string,
  toId: string,
): Workbench {
  if (!fromId || !toId || fromId === toId || current.ids.includes(toId)) {
    return current;
  }
  const idx = current.ids.indexOf(fromId);
  if (idx < 0) return current;
  const ids = current.ids.slice();
  ids[idx] = toId;
  return {
    ids,
    active: current.active === fromId ? toId : current.active,
    layout: replaceWindowIds(current.layout, new Map([[fromId, toId]])),
  };
}

export function readWorkbench(): Workbench | null {
  try {
    const saved = JSON.parse(sessionStorage.getItem(STORAGE_KEY) ?? "null");
    if (!Array.isArray(saved?.ids) || saved.ids.length > 6) return null;
    const fresh = chooseWindows(
      null,
      saved.ids.filter((id: unknown) => typeof id === "string"),
    );
    if (!fresh) return null;
    return {
      ...fresh,
      active: fresh.ids.includes(saved.active) ? saved.active : fresh.active,
      layout: validLayout(saved.layout, fresh.ids)
        ? saved.layout
        : fresh.layout,
    };
  } catch {
    return null;
  }
}

export function rememberWorkbench(state: Workbench | null, single?: string) {
  try {
    if (single) sessionStorage.setItem(SINGLE_KEY, single);
    else sessionStorage.removeItem(SINGLE_KEY);
    if (state) sessionStorage.setItem(STORAGE_KEY, JSON.stringify(state));
    else if (!single) sessionStorage.removeItem(STORAGE_KEY);
  } catch {
    /* Layout remains available for the lifetime of this page. */
  }
}

export function lastSessionPath(): string {
  try {
    const target = sessionStorage.getItem(SINGLE_KEY);
    if (target) return "/session/" + encodeURIComponent(target);
    const wb = readWorkbench();
    if (wb) {
      if (wb.ids.length === 1) {
        return "/session/" + encodeURIComponent(wb.ids[0]!);
      }
      return SPLIT_PATH;
    }
  } catch {
    /* Storage can be unavailable. */
  }
  return "/session";
}
