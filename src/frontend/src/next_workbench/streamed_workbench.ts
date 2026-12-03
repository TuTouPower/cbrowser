/**
 * Clean-slate frontend core: server-streamed authoritative view projection store
 * and native 1-6 split-screen workbench surface/input controller.
 *
 * Replaces multi-cache revision watermark juggling and nested third-party
 * remote-desktop iframe shims.
 */

export interface ViewDeltaMessage<T = Record<string, unknown>> {
  readonly seq: number;
  readonly entity_kind: "profile" | "proxy" | "group" | "settings" | "job";
  readonly entity_id: string;
  readonly change_type: "upserted" | "deleted";
  readonly payload: T | null;
}

export class StreamedViewStore {
  private lastSeq = 0;
  private readonly buckets: Record<string, Map<string, Record<string, unknown>>> = {
    profile: new Map(),
    proxy: new Map(),
    group: new Map(),
    settings: new Map(),
    job: new Map(),
  };
  private readonly listeners = new Set<() => void>();

  get currentSeq(): number {
    return this.lastSeq;
  }

  subscribe(listener: () => void): () => void {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  }

  applySnapshot(seq: number, entities: Record<string, Record<string, Record<string, unknown>>>): void {
    this.lastSeq = seq;
    for (const kind of Object.keys(this.buckets)) {
      const bucket = this.buckets[kind];
      if (!bucket) {
        continue;
      }
      bucket.clear();
      const incoming = entities[kind] ?? {};
      for (const [id, value] of Object.entries(incoming)) {
        bucket.set(id, value);
      }
    }
    this.emit();
  }

  applyDelta(delta: ViewDeltaMessage): boolean {
    if (delta.seq <= this.lastSeq) {
      return false;
    }
    this.lastSeq = delta.seq;
    const bucket = this.buckets[delta.entity_kind];
    if (!bucket) {
      return false;
    }
    if (delta.change_type === "deleted" || delta.payload === null) {
      bucket.delete(delta.entity_id);
    } else {
      bucket.set(delta.entity_id, delta.payload);
    }
    this.emit();
    return true;
  }

  list(kind: "profile" | "proxy" | "group" | "job"): Record<string, unknown>[] {
    const bucket = this.buckets[kind];
    return bucket ? Array.from(bucket.values()) : [];
  }

  get(kind: "profile" | "proxy" | "group" | "settings" | "job", id: string): Record<string, unknown> | undefined {
    return this.buckets[kind]?.get(id);
  }

  private emit(): void {
    for (const fn of this.listeners) {
      fn();
    }
  }
}

export interface SplitPaneSpec {
  readonly profileId: string;
  readonly remoteWidth: number;
  readonly remoteHeight: number;
  ratio: number;
  audioMuted: boolean;
}

export interface ViewportBox {
  readonly scale: number;
  readonly offsetX: number;
  readonly offsetY: number;
}

export interface OutboundInputPacket {
  readonly profileId: string;
  readonly kind: "key_down" | "key_up" | "ime_preedit" | "text_commit" | "blur_release_all";
  readonly code?: string;
  readonly text?: string;
}

const MAX_SPLIT_PANES = 6;

export class WorkbenchSurfaceManager {
  private readonly panes: SplitPaneSpec[] = [];
  private activeProfileId: string | null = null;
  private focusFullscreen = false;
  private readonly heldKeysByProfile = new Map<string, Set<string>>();
  public readonly dispatchedInputs: OutboundInputPacket[] = [];

  get isFocusFullscreen(): boolean {
    return this.focusFullscreen;
  }

  get focusedProfileId(): string | null {
    return this.activeProfileId;
  }

  getPanes(): readonly SplitPaneSpec[] {
    return this.panes;
  }

  setFocusFullscreen(enabled: boolean): void {
    this.focusFullscreen = enabled;
  }

  openOrFocusPane(spec: Omit<SplitPaneSpec, "ratio">): void {
    const existing = this.panes.find((p) => p.profileId === spec.profileId);
    if (!existing) {
      if (this.panes.length >= MAX_SPLIT_PANES) {
        throw new Error("max_split_panes_exceeded");
      }
      this.panes.push({ ...spec, ratio: 1 });
      this.rebalanceRatios();
    }
    this.focusPane(spec.profileId);
  }

  closePane(profileId: string): void {
    const idx = this.panes.findIndex((p) => p.profileId === profileId);
    if (idx === -1) {
      return;
    }
    if (this.activeProfileId === profileId) {
      this.releaseAllHeldKeys(profileId);
    }
    this.panes.splice(idx, 1);
    this.heldKeysByProfile.delete(profileId);
    this.rebalanceRatios();

    if (this.activeProfileId === profileId) {
      const nextIdx = Math.min(idx, this.panes.length - 1);
      const nextPane = nextIdx >= 0 ? this.panes[nextIdx] : undefined;
      this.activeProfileId = nextPane ? nextPane.profileId : null;
    }
  }

  swapPanes(profileIdA: string, profileIdB: string): void {
    const idxA = this.panes.findIndex((p) => p.profileId === profileIdA);
    const idxB = this.panes.findIndex((p) => p.profileId === profileIdB);
    if (idxA === -1 || idxB === -1 || idxA === idxB) {
      return;
    }
    const paneA = this.panes[idxA];
    const paneB = this.panes[idxB];
    if (!paneA || !paneB) {
      return;
    }
    this.panes[idxA] = paneB;
    this.panes[idxB] = paneA;
  }

  focusPane(profileId: string | null): void {
    if (this.activeProfileId && this.activeProfileId !== profileId) {
      this.releaseAllHeldKeys(this.activeProfileId);
    }
    if (profileId !== null && !this.panes.some((p) => p.profileId === profileId)) {
      throw new Error(`unknown_pane:${profileId}`);
    }
    this.activeProfileId = profileId;
  }

  computePaneViewport(profileId: string, containerWidth: number, containerHeight: number): ViewportBox {
    const pane = this.panes.find((p) => p.profileId === profileId);
    if (!pane) {
      throw new Error(`unknown_pane:${profileId}`);
    }
    const scale = Math.min(containerWidth / pane.remoteWidth, containerHeight / pane.remoteHeight);
    return {
      scale: Number(scale.toFixed(6)),
      offsetX: Number(((containerWidth - pane.remoteWidth * scale) / 2).toFixed(3)),
      offsetY: Number(((containerHeight - pane.remoteHeight * scale) / 2).toFixed(3)),
    };
  }

  sendKeyDown(code: string): boolean {
    if (!this.activeProfileId) {
      return false;
    }
    let set = this.heldKeysByProfile.get(this.activeProfileId);
    if (!set) {
      set = new Set();
      this.heldKeysByProfile.set(this.activeProfileId, set);
    }
    set.add(code);
    this.dispatchedInputs.push({ profileId: this.activeProfileId, kind: "key_down", code });
    return true;
  }

  sendKeyUp(code: string): boolean {
    if (!this.activeProfileId) {
      return false;
    }
    this.heldKeysByProfile.get(this.activeProfileId)?.delete(code);
    this.dispatchedInputs.push({ profileId: this.activeProfileId, kind: "key_up", code });
    return true;
  }

  commitStructuredText(text: string): boolean {
    if (!this.activeProfileId || text.length === 0) {
      return false;
    }
    this.dispatchedInputs.push({ profileId: this.activeProfileId, kind: "text_commit", text });
    return true;
  }

  private releaseAllHeldKeys(profileId: string): void {
    const held = this.heldKeysByProfile.get(profileId);
    if (!held || held.size === 0) {
      return;
    }
    for (const code of Array.from(held).sort()) {
      this.dispatchedInputs.push({ profileId, kind: "key_up", code });
    }
    held.clear();
    this.dispatchedInputs.push({ profileId, kind: "blur_release_all" });
  }

  private rebalanceRatios(): void {
    if (this.panes.length === 0) {
      return;
    }
    const share = Number((1 / this.panes.length).toFixed(6));
    for (const p of this.panes) {
      p.ratio = share;
    }
  }
}
