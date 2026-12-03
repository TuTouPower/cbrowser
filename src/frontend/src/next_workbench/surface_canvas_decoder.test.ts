import { describe, expect, it } from "vitest";
import {
  decodeSurfacePacketBinary,
  formatSleepDeferBadge,
  getCloneChoices,
} from "./surface_canvas_decoder";

describe("surface binary wire decoder & product guard presenters", () => {
  it("decodes CBSF binary frame packets byte-for-byte", () => {
    const buf = new Uint8Array(15 + 12 + 4);
    buf.set([0x43, 0x42, 0x53, 0x46], 0);
    const view = new DataView(buf.buffer);
    view.setUint32(4, 7, false);
    view.setUint8(8, 1);
    view.setInt16(9, 0, false);
    view.setInt16(11, -120, false);
    view.setUint16(13, 1, false);
    view.setUint16(15, 16, false);
    view.setUint16(17, 32, false);
    view.setUint16(19, 64, false);
    view.setUint16(21, 24, false);
    view.setUint32(23, 4, false);
    buf.set([0xde, 0xad, 0xbe, 0xef], 27);

    const decoded = decodeSurfacePacketBinary(buf);
    expect(decoded.frameSeq).toBe(7);
    expect(decoded.mode).toBe("lossless_dirty_tiles");
    expect(decoded.scrollDx).toBe(0);
    expect(decoded.scrollDy).toBe(-120);
    expect(decoded.tiles).toHaveLength(1);
    expect(decoded.tiles[0]?.x).toBe(16);
    expect(decoded.tiles[0]?.width).toBe(64);
    expect(Array.from(decoded.tiles[0]!.compressedPayload)).toEqual([0xde, 0xad, 0xbe, 0xef]);
  });

  it("exposes clear dual-mode clone choices and active-download sleep deferral badges", () => {
    const zhChoices = getCloneChoices("zh");
    expect(zhChoices).toHaveLength(2);
    expect(zhChoices[0]?.mode).toBe("template_new_identity");
    expect(zhChoices[1]?.mode).toBe("stateful_migration");

    expect(formatSleepDeferBadge("active_download", "zh")).toBe("正在下载文件，自动休眠已顺延");
    expect(formatSleepDeferBadge("active_audio", "en")).toBe("Audio playing — auto-sleep deferred");
    expect(formatSleepDeferBadge(null, "zh")).toBeNull();
  });
});
