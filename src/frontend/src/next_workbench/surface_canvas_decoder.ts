/**
 * Native binary dirty-rect surface frame decoder & product guard view models.
 *
 * Pairs 1-to-1 with `cbrowser.next_core.control_server.encode_surface_packet`
 * (`CBSF` binary wire framing) with zero Base64 or video-codec blur.
 */

export type DecodedStreamMode = "static_zero_frame" | "lossless_dirty_tiles" | "regional_motion";

export interface DecodedSurfaceTile {
  readonly x: number;
  readonly y: number;
  readonly width: number;
  readonly height: number;
  readonly compressedPayload: Uint8Array;
}

export interface DecodedSurfacePacket {
  readonly frameSeq: number;
  readonly mode: DecodedStreamMode;
  readonly scrollDx: number;
  readonly scrollDy: number;
  readonly tiles: readonly DecodedSurfaceTile[];
}

const MODE_MAP: Record<number, DecodedStreamMode> = {
  0: "static_zero_frame",
  1: "lossless_dirty_tiles",
  2: "regional_motion",
};

export function decodeSurfacePacketBinary(buffer: ArrayBuffer | Uint8Array): DecodedSurfacePacket {
  const bytes = buffer instanceof Uint8Array ? buffer : new Uint8Array(buffer);
  if (bytes.byteLength < 15) {
    throw new Error("truncated_surface_packet_header");
  }
  if (bytes[0] !== 0x43 || bytes[1] !== 0x42 || bytes[2] !== 0x53 || bytes[3] !== 0x46) {
    throw new Error("invalid_surface_packet_magic");
  }

  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const frameSeq = view.getUint32(4, false);
  const modeByte = view.getUint8(8);
  const mode = MODE_MAP[modeByte];
  if (!mode) {
    throw new Error(`unknown_stream_mode:${modeByte}`);
  }
  const scrollDx = view.getInt16(9, false);
  const scrollDy = view.getInt16(11, false);
  const tileCount = view.getUint16(13, false);

  let offset = 15;
  const tiles: DecodedSurfaceTile[] = [];
  for (let i = 0; i < tileCount; i += 1) {
    if (offset + 12 > bytes.byteLength) {
      throw new Error("truncated_tile_header");
    }
    const x = view.getUint16(offset, false);
    const y = view.getUint16(offset + 2, false);
    const width = view.getUint16(offset + 4, false);
    const height = view.getUint16(offset + 6, false);
    const len = view.getUint32(offset + 8, false);
    offset += 12;
    if (offset + len > bytes.byteLength) {
      throw new Error("truncated_tile_payload");
    }
    tiles.push({
      x,
      y,
      width,
      height,
      compressedPayload: bytes.subarray(offset, offset + len),
    });
    offset += len;
  }

  return { frameSeq, mode, scrollDx, scrollDy, tiles };
}

export interface DecodedAudioPacket {
  readonly seq: number;
  readonly sampleRate: number;
  readonly channels: number;
  readonly isAudible: boolean;
  readonly compressedPayload: Uint8Array;
}

export function isAudioPacketBinary(buffer: ArrayBuffer | Uint8Array): boolean {
  const bytes = buffer instanceof Uint8Array ? buffer : new Uint8Array(buffer);
  return (
    bytes.byteLength >= 16 &&
    bytes[0] === 0x43 &&
    bytes[1] === 0x42 &&
    bytes[2] === 0x41 &&
    bytes[3] === 0x55
  );
}

export function decodeAudioPacketBinary(buffer: ArrayBuffer | Uint8Array): DecodedAudioPacket {
  const bytes = buffer instanceof Uint8Array ? buffer : new Uint8Array(buffer);
  if (!isAudioPacketBinary(bytes)) {
    throw new Error("invalid_audio_packet_magic");
  }
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const seq = view.getUint32(4, false);
  const sampleRate = view.getUint16(8, false);
  const channels = view.getUint8(10);
  const flags = view.getUint8(11);
  const length = view.getUint32(12, false);
  if (16 + length > bytes.byteLength) {
    throw new Error("truncated_audio_packet_payload");
  }
  return {
    seq,
    sampleRate,
    channels,
    isAudible: (flags & 1) === 1,
    compressedPayload: bytes.subarray(16, 16 + length),
  };
}

export function pcmS16leToFloat32(pcmBytes: Uint8Array): Float32Array {
  const sampleCount = Math.floor(pcmBytes.byteLength / 2);
  const out = new Float32Array(sampleCount);
  const view = new DataView(pcmBytes.buffer, pcmBytes.byteOffset, pcmBytes.byteLength);
  for (let i = 0; i < sampleCount; i += 1) {
    const intSample = view.getInt16(i * 2, true);
    out[i] = intSample < 0 ? intSample / 32768 : intSample / 32767;
  }
  return out;
}

export type UiLocale = "zh" | "en";

export interface CloneChoiceCard {
  readonly mode: "template_new_identity" | "stateful_migration";
  readonly title: string;
  readonly description: string;
  readonly recommended: boolean;
}

export function getCloneChoices(locale: UiLocale): readonly CloneChoiceCard[] {
  if (locale === "zh") {
    return [
      {
        mode: "template_new_identity",
        title: "作为模板新建身份",
        description: "生成全新硬件指纹种子并清空历史登录态，安全用于注册或登录新账号。",
        recommended: true,
      },
      {
        mode: "stateful_migration",
        title: "完整登录态分身备份",
        description: "保留全部已登录凭证并严格锁定原设备硬件指纹，防止异地新设备风控封号。",
        recommended: false,
      },
    ];
  }
  return [
    {
      mode: "template_new_identity",
      title: "New Identity from Template",
      description: "Generates a fresh hardware seed with clean storage for a separate account.",
      recommended: true,
    },
    {
      mode: "stateful_migration",
      title: "Stateful Session Backup",
      description: "Preserves logged-in cookies while locking original device fingerprint to prevent security flags.",
      recommended: false,
    },
  ];
}

export function formatSleepDeferBadge(reason: string | null | undefined, locale: UiLocale): string | null {
  if (!reason) {
    return null;
  }
  const zhMap: Record<string, string> = {
    active_download: "正在下载文件，自动休眠已顺延",
    active_upload: "正在上传文件，自动休眠已顺延",
    active_audio: "正在播放音频，自动休眠已顺延",
  };
  const enMap: Record<string, string> = {
    active_download: "Download in progress — auto-sleep deferred",
    active_upload: "Upload in progress — auto-sleep deferred",
    active_audio: "Audio playing — auto-sleep deferred",
  };
  const table = locale === "zh" ? zhMap : enMap;
  return table[reason] ?? reason;
}
