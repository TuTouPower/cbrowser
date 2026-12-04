import { useRuntimeAlertsQuery } from "../features/profiles/useProfilesQuery";
import type { ApiClient } from "../shared/api/client";
import type { TranslationKey } from "../i18n";

export interface RuntimeSnapshot {
  runtimeError: string | null;
}

export type RuntimeErrorSource =
  | "start_failed"
  | "start_failed_retry"
  | "convergence_timeout"
  | "runtime_error";

export interface RuntimeErrorBanner {
  key: TranslationKey;
  params?: Record<string, string | number>;
}

/** t118 AC-008: classify the authoritative runtime-row error. The source
 * is the message written by the single runtime lifecycle owner (t115) —
 * never a transport/protocol failure, which has no runtime error row. */
export function classifyRuntimeError(message: string): RuntimeErrorSource {
  if (message.startsWith("Runtime convergence deadline exceeded")) {
    return "convergence_timeout";
  }
  if (message.startsWith("Runtime start failed")) {
    return message.includes("retry required")
      ? "start_failed_retry"
      : "start_failed";
  }
  return "runtime_error";
}

const BANNER_KEYS: Record<
  Exclude<RuntimeErrorSource, "runtime_error">,
  TranslationKey
> = {
  start_failed: "runtimeStartFailed",
  start_failed_retry: "runtimeStartFailedRetry",
  convergence_timeout: "runtimeConvergenceTimeout",
};

export function runtimeErrorBanner(message: string): RuntimeErrorBanner {
  const source = classifyRuntimeError(message);
  if (source === "runtime_error") {
    return { key: "runtimeError", params: { error: message } };
  }
  return { key: BANNER_KEYS[source] };
}

/** t098/t118: the global banner reads the compact alerts model — only
 * profiles with a live, intent-bound authoritative runtime error. */
export function useRuntimeSnapshot(client: ApiClient): RuntimeSnapshot {
  const { data: alerts } = useRuntimeAlertsQuery(client);
  const first = (alerts?.entries ?? []).find(
    (entry) => entry.last_coordinator_error,
  );
  return {
    runtimeError: first?.last_coordinator_error ?? null,
  };
}
