import { describe, expect, it, vi } from "vitest";
import { canWriteClipboard, isBrowserSecureContext } from "./clipboard";

function fakeWin(opts: {
  isSecureContext?: boolean;
  protocol?: string;
  hostname?: string;
  hasWriteText?: boolean;
}): Window {
  return {
    isSecureContext: opts.isSecureContext as boolean,
    location: {
      protocol: opts.protocol ?? "http:",
      hostname: opts.hostname ?? "localhost",
    } as Location,
    navigator: (opts.hasWriteText === false
      ? {}
      : { clipboard: { writeText: vi.fn(async () => undefined) } }) as unknown as Navigator,
  } as unknown as Window;
}

describe("clipboard capability gate (t126 AC-003 / AC-004)", () => {
  it("enables clipboard copy on loopback HTTP and HTTPS when writeText is available", () => {
    expect(canWriteClipboard(fakeWin({ isSecureContext: true }))).toBe(true);
    expect(
      canWriteClipboard(fakeWin({ protocol: "http:", hostname: "127.0.0.1" })),
    ).toBe(true);
    expect(
      canWriteClipboard(fakeWin({ protocol: "https:", hostname: "cbrowser.internal" })),
    ).toBe(true);
  });

  it("disables clipboard copy on non-secure LAN HTTP or when writeText is missing", () => {
    expect(
      canWriteClipboard(
        fakeWin({ isSecureContext: false, protocol: "http:", hostname: "lan-host.local" }),
      ),
    ).toBe(false);
    expect(
      isBrowserSecureContext(
        fakeWin({ protocol: "http:", hostname: "lan-host.local" }),
      ),
    ).toBe(false);
    expect(
      canWriteClipboard(fakeWin({ isSecureContext: true, hasWriteText: false })),
    ).toBe(false);
    expect(canWriteClipboard(undefined)).toBe(false);
  });
});
