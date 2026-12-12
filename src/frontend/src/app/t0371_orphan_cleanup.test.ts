import fs from "node:fs";
import path from "node:path";
import { isValidElement, type ReactNode } from "react";
import { Navigate, type RouteObject } from "react-router";
import { describe, expect, it } from "vitest";
import { routes } from "./router";

const FRONTEND_ROOT = path.resolve(import.meta.dirname, "../..");

const RETIRED_FILES = [
  "clean_slate.html",
  "vite.clean_slate.config.ts",
  "src/routes/PlaceholderPage.tsx",
  "src/features/browser-session/index.ts",
  "src/features/settings/SettingsPage.tsx",
  "src/features/settings/SettingsPage.test.tsx",
  "src/features/settings/SettingsPage.network.test.tsx",
  "src/features/profiles/ChromeImportDialog.tsx",
  "src/features/profiles/chrome_import_command.ts",
  "src/features/profiles/ChromeImportDialog.test.tsx",
  "src/next_workbench/CleanSlateApp.tsx",
  "src/next_workbench/EnvironmentsAndProxiesView.tsx",
  "src/next_workbench/WorkbenchSessionPage.tsx",
  "src/next_workbench/api_client.ts",
  "src/next_workbench/main_clean_slate.tsx",
  "src/next_workbench/streamed_workbench.ts",
  "src/next_workbench/next_frontend.test.tsx",
  "src/next_workbench/streamed_workbench.test.ts",
];

function collectRelativeReachableModules(entryFile: string): Set<string> {
  const visited = new Set<string>();
  const queue = [path.resolve(entryFile)];
  const importPattern =
    /(?:import|export)\s+(?:type\s+)?(?:[^"'`]*?\s+from\s+)?["'](\.[^"']+)["']|import\s*\(\s*["'](\.[^"']+)["']\s*\)/g;

  const resolveModule = (fromFile: string, specifier: string): string | null => {
    const base = path.resolve(path.dirname(fromFile), specifier);
    const candidates = [
      base,
      `${base}.ts`,
      `${base}.tsx`,
      `${base}.d.ts`,
      `${base}.js`,
      `${base}.json`,
      `${base}.css`,
      path.join(base, "index.ts"),
      path.join(base, "index.tsx"),
    ];
    for (const candidate of candidates) {
      if (fs.existsSync(candidate) && fs.statSync(candidate).isFile()) {
        return candidate;
      }
    }
    return null;
  };

  while (queue.length > 0) {
    const current = queue.pop()!;
    if (visited.has(current)) continue;
    visited.add(current);
    if (!/\.(ts|tsx)$/.test(current)) continue;
    const text = fs.readFileSync(current, "utf-8");
    for (const match of text.matchAll(importPattern)) {
      const specifier = match[1] ?? match[2];
      if (!specifier) continue;
      const resolved = resolveModule(current, specifier);
      expect(resolved, `Unresolvable import "${specifier}" from ${current}`).not.toBeNull();
      if (resolved && !visited.has(resolved)) {
        queue.push(resolved);
      }
    }
  }
  return visited;
}

describe("t0371 single production frontend entry and orphan cleanup", () => {
  it("keeps index.html as the sole build entry and removes retired prototypes and orphan files", () => {
    const pkg = JSON.parse(
      fs.readFileSync(path.join(FRONTEND_ROOT, "package.json"), "utf-8"),
    ) as { scripts: Record<string, string> };
    expect(pkg.scripts["build:clean-slate"]).toBeUndefined();
    expect(pkg.scripts.build).toBe("npm run check:node && tsc -b && vite build");

    for (const rel of RETIRED_FILES) {
      expect(
        fs.existsSync(path.join(FRONTEND_ROOT, rel)),
        `Retired file still present: ${rel}`,
      ).toBe(false);
    }

    const indexHtml = fs.readFileSync(
      path.join(FRONTEND_ROOT, "index.html"),
      "utf-8",
    );
    expect(indexHtml).toContain("/src/main.tsx");

    const reachable = collectRelativeReachableModules(
      path.join(FRONTEND_ROOT, "src/main.tsx"),
    );
    const relPaths = new Set(
      [...reachable].map((abs) =>
        path.relative(FRONTEND_ROOT, abs).replaceAll(path.sep, "/"),
      ),
    );
    expect(relPaths.has("src/next_workbench/NativeSurfaceCanvas.tsx")).toBe(true);
    expect(relPaths.has("src/next_workbench/surface_canvas_decoder.ts")).toBe(
      true,
    );
    expect(relPaths.has("src/features/settings/fontSetDisplayName.ts")).toBe(
      true,
    );
    expect(relPaths.has("src/features/settings/SettingsDialog.tsx")).toBe(true);

    for (const rel of RETIRED_FILES) {
      expect(relPaths.has(rel)).toBe(false);
    }
  });

  it("redirects /settings to / and excludes SettingsPage and PlaceholderPage routes while keeping core navigation routes", () => {
    const rootChildren = routes.find((r) => r.path === "/")?.children ?? [];
    const childPaths = rootChildren.map((r) => (r.index ? "" : r.path));
    expect(childPaths).toContain("");
    expect(childPaths).toContain("proxies");
    expect(childPaths).toContain("session/:profileId?");
    expect(childPaths).toContain("settings");

    const collectElementTypes = (node: ReactNode, out: Array<{ type: unknown; props: Record<string, unknown> }>) => {
      if (!isValidElement(node)) return;
      const props = (node.props ?? {}) as Record<string, unknown>;
      out.push({ type: node.type, props });
      if (props.children !== undefined) {
        if (Array.isArray(props.children)) {
          for (const child of props.children) collectElementTypes(child as ReactNode, out);
        } else {
          collectElementTypes(props.children as ReactNode, out);
        }
      }
    };

    const settingsRoute = rootChildren.find((r) => r.path === "settings");
    const settingsElements: Array<{ type: unknown; props: Record<string, unknown> }> = [];
    collectElementTypes(settingsRoute?.element, settingsElements);
    const navigateNode = settingsElements.find((entry) => entry.type === Navigate);
    expect(navigateNode, "settings route must redirect via <Navigate />").toBeDefined();
    expect(navigateNode?.props.to).toBe("/");
    expect(navigateNode?.props.replace).toBe(true);

    const allRoutes: RouteObject[] = [...routes];
    while (allRoutes.length > 0) {
      const route = allRoutes.pop()!;
      const elements: Array<{ type: unknown; props: Record<string, unknown> }> = [];
      collectElementTypes(route.element, elements);
      for (const entry of elements) {
        const fnName = typeof entry.type === "function" ? entry.type.name : "";
        expect(fnName).not.toBe("SettingsPage");
        expect(fnName).not.toBe("PlaceholderPage");
      }
      if (route.children) allRoutes.push(...route.children);
    }
  });
});
