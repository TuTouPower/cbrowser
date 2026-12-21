import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";
import {
  parseArtifactsChangedEvent,
  type ArtifactsChangedListener,
  type ProfileEventsClient,
} from "../../shared/api/sse";
import { useProfileEventsSync } from "../profiles/useProfilesQuery";
import { artifactKeys } from "./useArtifacts";

describe("p194 browser download SSE artifacts_changed sync", () => {
  it("parses valid artifacts_changed frames and rejects malformed frames", () => {
    expect(
      parseArtifactsChangedEvent({
        event: "artifacts_changed",
        profile_id: "prf_dl1",
        count: 2,
      }),
    ).toEqual({
      event: "artifacts_changed",
      profile_id: "prf_dl1",
      count: 2,
    });
    expect(parseArtifactsChangedEvent({ event: "artifacts_changed", profile_id: "" })).toBeNull();
    expect(parseArtifactsChangedEvent({ event: "other", profile_id: "prf_dl1" })).toBeNull();
  });

  it("invalidates artifactKeys.list(profileId) when artifacts_changed arrives over SSE", () => {
    const queryClient = new QueryClient();
    const invalidateSpy = vi.spyOn(queryClient, "invalidateQueries");
    let capturedListener: ArtifactsChangedListener | null = null;

    const stubSse = {
      onEvent: () => () => undefined,
      onReferenceEvent: () => () => undefined,
      onProbeJobProgress: () => () => undefined,
      onArtifactsEvent: (cb: ArtifactsChangedListener) => {
        capturedListener = cb;
        return () => {
          capturedListener = null;
        };
      },
      start: vi.fn(),
      stop: vi.fn(),
    } as unknown as ProfileEventsClient;

    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    );

    const { unmount } = renderHook(() => useProfileEventsSync(stubSse), { wrapper });
    expect(capturedListener).not.toBeNull();

    act(() => {
      capturedListener?.({ event: "artifacts_changed", profile_id: "prf_dl1", count: 1 });
    });

    expect(invalidateSpy).toHaveBeenCalledWith({
      queryKey: artifactKeys.list("prf_dl1"),
    });
    expect(invalidateSpy).toHaveBeenCalledWith({
      queryKey: artifactKeys.collectionPrefix(),
    });
    unmount();
  });
});
