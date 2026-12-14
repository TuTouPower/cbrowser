import { describe, expect, it } from "vitest";
import {
  classifyProfileField,
  diffProfileValues,
  hasRuntimeConfigChange,
} from "./profile_field_diff";
import {
  DEFAULT_PROFILE_CREATE_VALUES,
  type ProfileCreateRequest,
} from "../../shared/api/types";

// t058 A24: edit submits only the fields that differ from the initial
// values, and the field classification comes from the backend-generated
// module — instant fields apply without a config-version bump.
function baseValues(
  overrides: Partial<ProfileCreateRequest> = {},
): ProfileCreateRequest {
  return {
    name: "Original",
    ...DEFAULT_PROFILE_CREATE_VALUES,
    ...overrides,
  };
}

describe("profile_field_diff (t058 A24)", () => {
  it("classifies disable_idle_sleep and clipboard_sync as instant, matching the backend", () => {
    expect(classifyProfileField("clipboard_sync")).toBe("instant");
    expect(classifyProfileField("disable_idle_sleep")).toBe("instant");
    expect(classifyProfileField("name")).toBe("metadata");
    expect(classifyProfileField("timezone")).toBe("runtime");
    expect(classifyProfileField("allow_extensions")).toBe("runtime");
    expect(classifyProfileField("extension_ids")).toBe("runtime");
    expect(classifyProfileField("group_id")).toBe("metadata");
    expect(classifyProfileField("no_such_field")).toBeNull();
  });

  it("returns an empty diff when nothing changed", () => {
    expect(diffProfileValues(baseValues(), baseValues())).toEqual({});
  });

  it("returns only the changed timezone when only the timezone changes", () => {
    const diff = diffProfileValues(
      baseValues({ timezone: "America/New_York" }),
      baseValues({ timezone: "Europe/London" }),
    );
    expect(diff).toEqual({ timezone: "America/New_York" });
  });

  it("keeps linked fields together: timezone plus its locale change", () => {
    const diff = diffProfileValues(
      baseValues({ timezone: "Asia/Shanghai", locale: "zh-CN" }),
      baseValues({ timezone: "Europe/London", locale: "en-US" }),
    );
    expect(diff).toEqual({ timezone: "Asia/Shanghai", locale: "zh-CN" });
  });

  it("compares array fields by value, not by identity", () => {
    expect(
      diffProfileValues(
        baseValues({ extension_ids: ["a".repeat(64)] }),
        baseValues({ extension_ids: ["a".repeat(64)] }),
      ),
    ).toEqual({});
    expect(
      diffProfileValues(
        baseValues({ extension_ids: ["a".repeat(64), "b".repeat(64)] }),
        baseValues({ extension_ids: ["a".repeat(64)] }),
      ),
    ).toEqual({ extension_ids: ["a".repeat(64), "b".repeat(64)] });
  });

  it("does not count a metadata-only or instant disable_idle_sleep change as a runtime change", () => {
    expect(
      hasRuntimeConfigChange(
        baseValues({ notes: "a note", disable_idle_sleep: true }),
        baseValues(),
      ),
    ).toBe(false);
  });

  it("counts a runtime field change as a runtime change", () => {
    expect(
      hasRuntimeConfigChange(
        baseValues({ timezone: "Asia/Shanghai" }),
        baseValues({ timezone: "Europe/London" }),
      ),
    ).toBe(true);
  });

  it("counts allow_extensions and extension_ids changes as runtime changes", () => {
    expect(
      hasRuntimeConfigChange(
        baseValues({ allow_extensions: true }),
        baseValues({ allow_extensions: false }),
      ),
    ).toBe(true);
    expect(
      hasRuntimeConfigChange(
        baseValues({ extension_ids: ["a".repeat(64)] }),
        baseValues({ extension_ids: [] }),
      ),
    ).toBe(true);
    expect(
      hasRuntimeConfigChange(
        baseValues({ extension_ids: ["b".repeat(64), "a".repeat(64)] }),
        baseValues({ extension_ids: ["a".repeat(64), "b".repeat(64)] }),
      ),
    ).toBe(true);
  });

  it("does not count an instant-only change as a runtime change", () => {
    expect(
      hasRuntimeConfigChange(
        baseValues({ disable_idle_sleep: false }),
        baseValues({ disable_idle_sleep: true }),
      ),
    ).toBe(false);
  });

  it("t131: classifies clipboard_sync as instant and excludes retired geoip and include_cjk_fonts", () => {
    expect(classifyProfileField("clipboard_sync")).toBe("instant");
    expect(classifyProfileField("geoip")).toBeNull();
    expect(classifyProfileField("include_cjk_fonts")).toBeNull();
    expect(
      hasRuntimeConfigChange(
        baseValues({ clipboard_sync: false }),
        baseValues({ clipboard_sync: true }),
      ),
    ).toBe(false);
  });
});
