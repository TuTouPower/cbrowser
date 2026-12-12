import { describe, expect, it } from "vitest";
import { en, zh, type TranslationKey } from "../../i18n";
import { formatFontSetDisplayName } from "./fontSetDisplayName";

function makeTranslator(dict: Record<string, string>) {
  return (key: TranslationKey, params?: Record<string, string | number>) => {
    let text = dict[key] ?? key;
    if (params) {
      for (const [k, v] of Object.entries(params)) {
        text = text.replace(`{${k}}`, String(v));
      }
    }
    return text;
  };
}

describe("formatFontSetDisplayName", () => {
  const tEn = makeTranslator(en);
  const tZh = makeTranslator(zh);

  it("maps macOS platform font packs to localized macOS core label", () => {
    const label = formatFontSetDisplayName(
      {
        platform: "macos",
        set_id: "pingfang",
        source: "macOS",
        source_version: "14",
      },
      tEn,
    );
    expect(label).toBe(en.fontSetMacosCore);
  });

  it("maps CJK/Office font packs regardless of source metadata casing", () => {
    for (const marker of ["CJK", "Office", "zh-cn", "YaHei"]) {
      expect(
        formatFontSetDisplayName(
          {
            platform: "windows",
            set_id: `win-${marker}`,
            source: null,
            source_version: null,
          },
          tZh,
        ),
      ).toBe(zh.fontSetOfficeCjk);
    }
  });

  it("maps standard Windows font packs to localized Windows core label", () => {
    expect(
      formatFontSetDisplayName(
        {
          platform: "windows",
          set_id: "win11",
          source: "Windows 11 Enterprise",
          source_version: "10.0.22631",
        },
        tEn,
      ),
    ).toBe(en.fontSetWindowsCore);
  });

  it("falls back to formatted custom pack label for non-standard platforms", () => {
    expect(
      formatFontSetDisplayName(
        {
          platform: "linux",
          set_id: "custom-1",
          source: null,
          source_version: null,
        },
        tEn,
      ),
    ).toBe("linux Font Pack");
  });
});
