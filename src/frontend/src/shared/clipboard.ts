/**
 * Browser clipboard capability gate (t126).
 */

function isPotentiallyTrustworthyLocation(loc: Location | undefined): boolean {
  if (!loc) return false;
  if (loc.protocol === "https:") return true;
  if (loc.protocol === "http:") {
    const host = loc.hostname.toLowerCase();
    return (
      host === "localhost" ||
      host === "127.0.0.1" ||
      host === "[::1]" ||
      host === "::1" ||
      host.endsWith(".localhost")
    );
  }
  return false;
}

export function isBrowserSecureContext(
  win: Window | undefined = typeof window !== "undefined" ? window : undefined,
): boolean {
  if (!win) return false;
  if (typeof win.isSecureContext === "boolean") {
    return win.isSecureContext;
  }
  return isPotentiallyTrustworthyLocation(win.location);
}

export function canWriteClipboard(
  win: Window | undefined = typeof window !== "undefined" ? window : undefined,
): boolean {
  if (!win || !isBrowserSecureContext(win)) return false;
  return typeof win.navigator?.clipboard?.writeText === "function";
}
