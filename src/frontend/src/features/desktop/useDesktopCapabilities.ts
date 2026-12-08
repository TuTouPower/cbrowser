import { useQuery } from "@tanstack/react-query";
import { useApiClient } from "../../shared/api/client_context";
import type { RuntimeCapabilitiesResponse } from "../../shared/api/types";

/**
 * Conservative default used until the backend capabilities arrive and in
 * Docker deployments where the endpoint is unavailable: the classic
 * container runtime with remote viewing enabled. Keeping this as the
 * fallback means an unauthenticated or older backend never hides features.
 */
export const CONTAINER_CAPABILITIES: RuntimeCapabilitiesResponse = {
  runtime_mode: "container",
  container_mode: true,
  remote_display_supported: true,
  window_activation_supported: false,
  runnable_platforms: ["windows", "macos"],
  ip_protection_level: "container_netns",
};

export const capabilitiesKeys = {
  all: ["system-capabilities"] as const,
};

export interface DesktopCapabilities extends RuntimeCapabilitiesResponse {
  isDesktop: boolean;
  loading: boolean;
}

/** Capability-driven shell state shared by navigation, env actions and settings. */
export function useDesktopCapabilities(): DesktopCapabilities {
  const client = useApiClient();
  const query = useQuery({
    queryKey: capabilitiesKeys.all,
    queryFn: () => client.system.capabilities(),
    staleTime: Infinity,
    retry: false,
  });
  const data = query.data ?? CONTAINER_CAPABILITIES;
  return {
    ...data,
    isDesktop: data.runtime_mode === "desktop",
    loading: query.isLoading,
  };
}

export function isPlatformRunnable(
  capabilities: Pick<RuntimeCapabilitiesResponse, "runnable_platforms">,
  platform: string | null | undefined,
): boolean {
  const value = platform ?? "windows";
  return capabilities.runnable_platforms.includes(value);
}

/** Single-platform runtimes (the macOS desktop) lock environment creation. */
export function lockedPlatform(
  capabilities: Pick<RuntimeCapabilitiesResponse, "runnable_platforms">,
): "windows" | "macos" | null {
  if (capabilities.runnable_platforms.length !== 1) return null;
  const only = capabilities.runnable_platforms[0];
  return only === "macos" || only === "windows" ? only : null;
}
