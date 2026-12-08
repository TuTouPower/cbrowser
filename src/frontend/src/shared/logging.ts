/**
 * Frontend log channel (t058 A27).
 *
 * Render errors and other frontend faults are recorded here — an
 * in-memory ring buffer plus a `window` CustomEvent host and diagnostics
 * tooling can subscribe to — instead of being dropped or printed as a
 * console debug line. The buffer is bounded so a render loop cannot
 * grow it without limit; entries are plain data (no React internals).
 */

export type FrontendLogLevel = "error";

export interface FrontendLogEntry {
  level: FrontendLogLevel;
  message: string;
  stack?: string;
  componentStack?: string;
  source?: string;
  /** ISO timestamp of the record. */
  at: string;
}

export const FRONTEND_LOG_EVENT = "cbrowser:frontend-log";

const MAX_ENTRIES = 100;
const REDACTED = "<redacted>";

const URL_USERINFO = /([a-z][a-z0-9+.-]*:\/\/)[^/@\s:]+(?::[^/@\s]*)?@/gi;
const BEARER = /\b(Bearer\s+)[A-Za-z0-9._~+/=-]+/gi;
const OPAQUE_TOKEN = /\bc(?:imp|bat)_[A-Za-z0-9._~+/=-]+/g;
const SESSION_COOKIE = /\b(cbrowser_(?:session|csrf)=)[^;\s"',]+/gi;
const SENSITIVE_PAIR =
  /\b(token|password|passwd|secret|api[_-]?key|authorization)\s*[:=]\s*("[^"]*"|'[^']*'|[^\s,;"'}]+)/gi;

/** t0349 AC-0005: keep credentials and cookies out of the frontend log ring. */
export function redactLogText(text: string): string {
  return text
    .replace(URL_USERINFO, `$1${REDACTED}@`)
    .replace(BEARER, `$1${REDACTED}`)
    .replace(OPAQUE_TOKEN, REDACTED)
    .replace(SESSION_COOKIE, `$1${REDACTED}`)
    .replace(SENSITIVE_PAIR, `$1=${REDACTED}`);
}

const entries: FrontendLogEntry[] = [];

function toMessage(error: unknown): string {
  if (error instanceof Error) return redactLogText(error.message);
  return redactLogText(String(error));
}

function toStack(error: unknown): string | undefined {
  return error instanceof Error
    ? error.stack
      ? redactLogText(error.stack)
      : undefined
    : undefined;
}

export const frontendLog = {
  logError(
    error: unknown,
    context: { source?: string; componentStack?: string | null } = {},
  ): FrontendLogEntry {
    const entry: FrontendLogEntry = {
      level: "error",
      message: toMessage(error),
      stack: toStack(error),
      componentStack: context.componentStack ?? undefined,
      source: context.source,
      at: new Date().toISOString(),
    };
    entries.push(entry);
    while (entries.length > MAX_ENTRIES) {
      entries.shift();
    }
    if (
      typeof window !== "undefined" &&
      typeof window.dispatchEvent === "function"
    ) {
      window.dispatchEvent(
        new CustomEvent(FRONTEND_LOG_EVENT, { detail: entry }),
      );
    }
    return entry;
  },

  getEntries(): FrontendLogEntry[] {
    return [...entries];
  },

  clear(): void {
    entries.length = 0;
  },
};
