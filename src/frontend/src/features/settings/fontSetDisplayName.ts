import type { TranslationKey } from "../../i18n";
import type { FontSetInfo } from "../../shared/api/types";

export function formatFontSetDisplayName(
  fontSet: Pick<
    FontSetInfo,
    "platform" | "set_id" | "source" | "source_version"
  >,
  t: (key: TranslationKey, params?: Record<string, string | number>) => string,
): string {
  const hay =
    `${fontSet.set_id} ${fontSet.source ?? ""} ${fontSet.source_version ?? ""}`.toLowerCase();
  if (fontSet.platform === "macos") {
    return t("fontSetMacosCore");
  }
  if (
    hay.includes("cjk") ||
    hay.includes("office") ||
    hay.includes("zh") ||
    hay.includes("yahei")
  ) {
    return t("fontSetOfficeCjk");
  }
  if (fontSet.platform === "windows") {
    return t("fontSetWindowsCore");
  }
  return t("fontSetCustomPack", {
    platform:
      fontSet.platform === "windows"
        ? t("formPlatformWindows")
        : fontSet.platform === "macos"
          ? t("formPlatformMacos")
          : fontSet.platform,
  });
}
