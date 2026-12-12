import "@testing-library/jest-dom/vitest";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen } from "@testing-library/react";
import { I18nProvider } from "../../i18n";
import {
  CollectionPagination,
  CopyFeedbackButton,
  Popover,
  RollingNumber,
  SmoothHeight,
  cn,
  useCopyFeedback,
} from "./index";

describe("ui-motion-craft primitives & stress invariants", () => {
  it("cn preserves custom typography tokens while deduplicating semantic color utilities", () => {
    const merged = cn(
      "font-ui text-label-md text-on-surface shadow-card",
      "text-on-accent shadow-lg",
    );
    expect(merged).toContain("text-label-md");
    expect(merged).toContain("text-on-accent");
    expect(merged).not.toContain("text-on-surface");
    expect(merged).toContain("shadow-lg");
    expect(merged).not.toContain("shadow-card");
  });

  it("RollingNumber renders tabular-nums light-DOM digits with prefix and suffix", () => {
    const { rerender } = render(
      <div data-testid="metric">
        <RollingNumber value={42} format={{ useGrouping: false }} suffix="ms" />
      </div>,
    );
    expect(screen.getByTestId("metric")).toHaveTextContent("42ms");
    expect(
      screen.getByTestId("metric").querySelector(".tabular-nums"),
    ).not.toBeNull();

    rerender(
      <div data-testid="metric">
        <RollingNumber
          value={128}
          format={{ useGrouping: false }}
          suffix="ms"
        />
      </div>,
    );
    expect(screen.getByTestId("metric")).toHaveTextContent("128ms");
  });

  it("RollingNumber preserves light-DOM readable text and aria-hidden Shadow DOM NumberFlow in real-browser mode (t0377)", () => {
    const originalUserAgentDescriptor = Object.getOwnPropertyDescriptor(
      window.navigator,
      "userAgent",
    );
    const originalAnimateDescriptor = Object.getOwnPropertyDescriptor(
      Element.prototype,
      "animate",
    );

    Object.defineProperty(window.navigator, "userAgent", {
      configurable: true,
      value:
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
    });
    Object.defineProperty(Element.prototype, "animate", {
      configurable: true,
      writable: true,
      value: vi.fn(() => ({
        finished: Promise.resolve(),
        cancel: vi.fn(),
        finish: vi.fn(),
      })),
    });

    try {
      const { unmount } = render(
        <div data-testid="browser-metric">
          <RollingNumber
            value={42}
            format={{ useGrouping: false }}
            suffix="ms"
          />
        </div>,
      );

      const container = screen.getByTestId("browser-metric");
      expect(container).toHaveTextContent("42ms");
      const flowEl = container.querySelector("number-flow-react");
      expect(flowEl).not.toBeNull();
      expect(flowEl).toHaveAttribute("aria-hidden", "true");
      const srNode = container.querySelector(".sr-only");
      expect(srNode).not.toBeNull();
      expect(srNode).toHaveTextContent("42ms");
      expect(srNode?.parentElement?.className).toContain("relative");
      unmount();

      render(
        <div data-testid="browser-metric-updated">
          <RollingNumber
            value={128}
            format={{ useGrouping: false }}
            suffix="ms"
          />
        </div>,
      );
      const updated = screen.getByTestId("browser-metric-updated");
      expect(updated).toHaveTextContent("128ms");
      expect(updated.querySelector(".sr-only")).toHaveTextContent("128ms");
    } finally {
      if (originalUserAgentDescriptor) {
        Object.defineProperty(
          window.navigator,
          "userAgent",
          originalUserAgentDescriptor,
        );
      } else {
        delete (window.navigator as { userAgent?: string }).userAgent;
      }
      if (originalAnimateDescriptor) {
        Object.defineProperty(
          Element.prototype,
          "animate",
          originalAnimateDescriptor,
        );
      } else {
        delete (Element.prototype as { animate?: unknown }).animate;
      }
    }
  });

  it("SmoothHeight renders dynamic content without clipping or blocking updates", () => {
    function DynamicCard() {
      const [expanded, setExpanded] = useState(false);
      return (
        <div>
          <button type="button" onClick={() => setExpanded((prev) => !prev)}>
            toggle
          </button>
          <SmoothHeight>
            <div>{expanded ? "Expanded details body" : "Compact"}</div>
          </SmoothHeight>
        </div>
      );
    }
    render(<DynamicCard />);
    expect(screen.getByText("Compact")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "toggle" }));
    expect(screen.getByText("Expanded details body")).toBeInTheDocument();
  });

  it("CopyFeedbackButton morphs Copy -> Copied and sweeps back after timeout", async () => {
    vi.useFakeTimers();
    const writeText = vi.fn(async () => undefined);
    Object.defineProperty(window, "isSecureContext", {
      configurable: true,
      value: true,
    });
    Object.defineProperty(window.navigator, "clipboard", {
      configurable: true,
      value: { writeText },
    });

    function CopyHarness() {
      const { copied, triggerCopy } = useCopyFeedback(500);
      return (
        <div>
          <code
            data-testid="copy-target"
            className={copied ? "copy-sweep-active" : ""}
          >
            ws://127.0.0.1:19443/cdp
          </code>
          <CopyFeedbackButton
            data-testid="copy-btn"
            copied={copied}
            copyLabel="Copy"
            copiedLabel="Copied"
            onClick={() => void triggerCopy("ws://127.0.0.1:19443/cdp")}
          />
        </div>
      );
    }

    render(<CopyHarness />);
    expect(screen.getByTestId("copy-btn")).toHaveTextContent("Copy");

    await act(async () => {
      fireEvent.click(screen.getByTestId("copy-btn"));
    });
    expect(writeText).toHaveBeenCalledWith("ws://127.0.0.1:19443/cdp");
    expect(screen.getByTestId("copy-btn")).toHaveTextContent("Copied");
    expect(screen.getByTestId("copy-target").className).toContain(
      "copy-sweep-active",
    );

    act(() => {
      vi.advanceTimersByTime(600);
    });
    expect(screen.getByTestId("copy-btn")).toHaveTextContent("Copy");
    vi.useRealTimers();
  });

  it("handles rapid 5-click mid-flight stress toggling on pagination and popovers without locking", () => {
    function RapidHarness() {
      const [page, setPage] = useState(1);
      return (
        <I18nProvider>
          <div>
            <Popover
              ariaLabel="Quick menu"
              trigger={<button type="button">Menu</button>}
            >
              <div>Menu panel</div>
            </Popover>
            <CollectionPagination
              testIdPrefix="stress"
              page={page}
              totalPages={5}
              total={100}
              pageSize={20}
              onPageChange={setPage}
              onPageSizeChange={() => undefined}
            />
          </div>
        </I18nProvider>
      );
    }

    render(<RapidHarness />);
    const menuTrigger = screen.getByRole("button", { name: "Menu" });
    for (let i = 0; i < 5; i += 1) {
      fireEvent.click(menuTrigger);
    }
    expect(
      screen.getByRole("dialog", { name: "Quick menu" }),
    ).toBeInTheDocument();
    fireEvent.click(menuTrigger);
    expect(screen.queryByRole("dialog", { name: "Quick menu" })).toBeNull();

    for (const target of [2, 4, 3, 5, 2]) {
      fireEvent.click(screen.getByTestId(`stress-page-${target}`));
    }
    expect(screen.getByTestId("stress-page-2")).toHaveAttribute(
      "aria-current",
      "page",
    );
  });
});
