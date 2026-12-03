import { describe, expect, it } from "vitest";
import { StreamedViewStore, WorkbenchSurfaceManager } from "./streamed_workbench";

describe("clean-slate streamed view & native split-screen workbench", () => {
  it("fences stale seq and applies live incremental deltas", () => {
    const store = new StreamedViewStore();
    let notifications = 0;
    store.subscribe(() => {
      notifications += 1;
    });

    store.applySnapshot(10, {
      profile: {
        prf_1: { profile_id: "prf_1", name: "US-Store", observed_state: "stopped" },
      },
    });
    expect(store.currentSeq).toBe(10);
    expect(store.list("profile")).toHaveLength(1);

    const appliedStale = store.applyDelta({
      seq: 9,
      entity_kind: "profile",
      entity_id: "prf_1",
      change_type: "upserted",
      payload: { profile_id: "prf_1", name: "Stale", observed_state: "error" },
    });
    expect(appliedStale).toBe(false);
    expect(store.get("profile", "prf_1")?.name).toBe("US-Store");
    expect(notifications).toBe(1);

    const appliedLive = store.applyDelta({
      seq: 11,
      entity_kind: "profile",
      entity_id: "prf_1",
      change_type: "upserted",
      payload: { profile_id: "prf_1", name: "US-Store", observed_state: "running" },
    });
    expect(appliedLive).toBe(true);
    expect(store.get("profile", "prf_1")?.observed_state).toBe("running");
    expect(notifications).toBe(2);
  });

  it("enforces 1-6 split panes, locks remote geometry, and releases stuck modifiers on focus switch", () => {
    const mgr = new WorkbenchSurfaceManager();
    mgr.openOrFocusPane({ profileId: "p1", remoteWidth: 1920, remoteHeight: 1080, audioMuted: false });
    mgr.openOrFocusPane({ profileId: "p2", remoteWidth: 1440, remoteHeight: 900, audioMuted: true });
    expect(mgr.focusedProfileId).toBe("p2");

    mgr.focusPane("p1");
    mgr.sendKeyDown("MetaLeft");
    mgr.sendKeyDown("KeyC");

    mgr.focusPane("p2");
    const p1Ups = mgr.dispatchedInputs.filter((x) => x.profileId === "p1" && x.kind === "key_up");
    expect(p1Ups.map((x) => x.code)).toEqual(["KeyC", "MetaLeft"]);

    expect(mgr.commitStructuredText("你好世界👨‍💻𠀀")).toBe(true);
    expect(mgr.dispatchedInputs.at(-1)?.text).toBe("你好世界👨‍💻𠀀");

    const box = mgr.computePaneViewport("p2", 711, 503);
    expect(box.scale).toBe(Number((711 / 1440).toFixed(6)));
    expect(box.offsetY).toBeGreaterThan(0);

    mgr.setFocusFullscreen(true);
    expect(mgr.isFocusFullscreen).toBe(true);
    expect(mgr.getPanes()).toHaveLength(2);

    mgr.closePane("p2");
    expect(mgr.focusedProfileId).toBe("p1");
    expect(mgr.getPanes()).toHaveLength(1);
  });
});
