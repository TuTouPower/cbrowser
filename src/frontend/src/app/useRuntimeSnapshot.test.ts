import { describe, expect, it } from "vitest";
import { en, zh } from "../i18n";
import { classifyRuntimeError, runtimeErrorBanner } from "./useRuntimeSnapshot";

describe("runtime error banner authority mapping (t118 AC-008)", () => {
  it("maps the runtime start failure sources", () => {
    expect(classifyRuntimeError("Runtime start failed")).toBe("start_failed");
    expect(
      classifyRuntimeError("Runtime start failed; retry required"),
    ).toBe("start_failed_retry");
    expect(runtimeErrorBanner("Runtime start failed").key).toBe(
      "runtimeStartFailed",
    );
    expect(
      runtimeErrorBanner("Runtime start failed; retry required").key,
    ).toBe("runtimeStartFailedRetry");
  });

  it("maps the business convergence timeout separately", () => {
    expect(
      classifyRuntimeError("Runtime convergence deadline exceeded"),
    ).toBe("convergence_timeout");
    expect(
      runtimeErrorBanner("Runtime convergence deadline exceeded").key,
    ).toBe("runtimeConvergenceTimeout");
  });

  it("keeps unknown authoritative details as a generic runtime error", () => {
    expect(classifyRuntimeError("Runtime policy rejected")).toBe(
      "runtime_error",
    );
    expect(runtimeErrorBanner("Runtime policy rejected")).toEqual({
      key: "runtimeError",
      params: { error: "Runtime policy rejected" },
    });
  });

  it("provides non-coordinator en/zh banner copy for all authoritative sources", () => {
    expect(en.runtimeStartFailed).toBe("Runtime start failed");
    expect(en.runtimeStartFailedRetry).toBe("Runtime start failed; retry required");
    expect(en.runtimeConvergenceTimeout).toBe("Runtime convergence timed out");
    expect(zh.runtimeStartFailed).toBe("运行时启动失败");
    expect(zh.runtimeStartFailedRetry).toBe("运行时启动失败，需要重试");
    expect(zh.runtimeConvergenceTimeout).toBe("运行时收敛超时");
    for (const copy of [
      zh.runtimeStartFailed,
      zh.runtimeStartFailedRetry,
      zh.runtimeConvergenceTimeout,
      zh.runtimeError,
    ]) {
      expect(copy).not.toContain("协调错误");
    }
  });
});
