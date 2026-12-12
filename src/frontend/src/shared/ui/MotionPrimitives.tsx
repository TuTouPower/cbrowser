import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ButtonHTMLAttributes,
  type ReactNode,
} from "react";
import NumberFlow, { type Format } from "@number-flow/react";
import {
  AnimatePresence,
  motion,
  type AnimatePresenceProps,
  type Transition,
} from "motion/react";
import { Check, Copy } from "lucide-react";
import { canWriteClipboard } from "../clipboard";
import { cn } from "./cn";

export const IS_JSDOM =
  typeof navigator !== "undefined" && /jsdom/i.test(navigator.userAgent);

/**
 * Wraps `AnimatePresence` in real browsers while unmounting synchronously on the
 * commit tick in headless JSDOM unit tests so synchronous DOM removal assertions
 * and Radix FocusScope focus restoration never contend with synthetic timers.
 */
export function Presence({
  children,
  ...props
}: AnimatePresenceProps & { children: ReactNode }) {
  if (IS_JSDOM) {
    return <>{children}</>;
  }
  return <AnimatePresence {...props}>{children}</AnimatePresence>;
}

/** Snappy UI pill, segmented control, row & auto-height spring (ui-motion-craft). */
export const SPRING_SNAPPY: Transition = {
  type: "spring",
  duration: 0.34,
  bounce: 0.14,
};

/** Gentle modal, card expansion & drawer spring. */
export const SPRING_GENTLE: Transition = {
  type: "spring",
  duration: 0.42,
  bounce: 0.1,
};

/** Crisp zero-overshoot settle for switches, chevrons & layout snaps. */
export const SPRING_CRISP: Transition = {
  type: "spring",
  duration: 0.26,
  bounce: 0,
};

/** Strong ease-out deceleration curve for hover/press/popover entrances. */
export const EASE_OUT_QUINT = [0.23, 1, 0.32, 1] as const;

export const POPOVER_ENTER_TRANSITION: Transition = {
  duration: 0.17,
  ease: EASE_OUT_QUINT,
};

/** Asymmetric exit (~20% faster than entrance so dismissal never blocks input). */
export const POPOVER_EXIT_TRANSITION: Transition = {
  duration: 0.13,
  ease: EASE_OUT_QUINT,
};

/** Synchronizes controlled/uncontrolled open state so Presence stays mounted outside conditions. */
export function useControllableOpen(
  controlledOpen: boolean | undefined,
  defaultOpen = false,
  onOpenChange?: (open: boolean) => void,
): [boolean, (next: boolean) => void] {
  const [uncontrolledOpen, setUncontrolledOpen] = useState(defaultOpen);
  const isControlled = controlledOpen !== undefined;
  const open = isControlled ? controlledOpen : uncontrolledOpen;

  const setOpen = useCallback(
    (next: boolean) => {
      if (!isControlled) {
        setUncontrolledOpen(next);
      }
      onOpenChange?.(next);
    },
    [isControlled, onOpenChange],
  );

  return [open, setOpen];
}

/** Measures an inner wrapper with ResizeObserver to drive zero-snap spring height containers. */
export function useElementHeight<T extends HTMLElement>() {
  const ref = useRef<T | null>(null);
  const [height, setHeight] = useState<number | "auto">("auto");

  useEffect(() => {
    const node = ref.current;
    if (!node || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entry]) => {
      if (!entry) return;
      const measured =
        entry.borderBoxSize?.[0]?.blockSize ?? entry.contentRect.height;
      if (measured > 0) {
        setHeight(measured);
      }
    });
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  return { ref, height };
}

/** Zero-snap auto-height container that smoothly springs height as inner views or banners swap. */
export function SmoothHeight({
  children,
  className,
  innerClassName,
}: {
  children: ReactNode;
  className?: string;
  innerClassName?: string;
}) {
  const { ref, height } = useElementHeight<HTMLDivElement>();
  return (
    <motion.div
      animate={{ height }}
      transition={SPRING_SNAPPY}
      className={cn("overflow-hidden", className)}
    >
      <div ref={ref} className={innerClassName}>
        {children}
      </div>
    </motion.div>
  );
}

function canUseNumberFlow(): boolean {
  return (
    typeof window !== "undefined" &&
    typeof Element !== "undefined" &&
    typeof Element.prototype.animate === "function" &&
    !(typeof navigator !== "undefined" && /jsdom/i.test(navigator.userAgent))
  );
}

/**
 * Tabular rolling numeric counter backed by `@number-flow/react` in real browsers,
 * with deterministic light-DOM tabular text rendering in headless/JSDOM environments.
 */
export function RollingNumber({
  value,
  format,
  locales,
  prefix,
  suffix,
  className,
}: {
  value: number;
  format?: Format;
  locales?: Intl.LocalesArgument;
  prefix?: string;
  suffix?: string;
  className?: string;
}) {
  const formattedFallback = useMemo(() => {
    try {
      return new Intl.NumberFormat(locales, format).format(value);
    } catch {
      return String(value);
    }
  }, [value, locales, format]);

  const formattedText = `${prefix ?? ""}${formattedFallback}${suffix ?? ""}`;

  if (!canUseNumberFlow()) {
    return <span className={cn("tabular-nums", className)}>{formattedText}</span>;
  }

  return (
    <span className={cn("relative inline-block tabular-nums", className)}>
      <span className="sr-only">{formattedText}</span>
      <NumberFlow
        aria-hidden="true"
        value={value}
        format={format}
        locales={locales}
        prefix={prefix}
        suffix={suffix}
      />
    </span>
  );
}

/** Coordinates multi-stage copy confirmation (icon morph + target highlight sweep). */
export function useCopyFeedback(resetMs = 1600) {
  const [copied, setCopied] = useState(false);
  const timerRef = useRef<number | null>(null);

  useEffect(() => {
    return () => {
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current);
      }
    };
  }, []);

  const triggerCopy = useCallback(
    async (text: string, onSuccess?: () => void, onError?: () => void) => {
      if (!canWriteClipboard()) {
        onError?.();
        return false;
      }
      try {
        await window.navigator.clipboard.writeText(text);
      } catch {
        onError?.();
        return false;
      }
      setCopied(true);
      if (timerRef.current !== null) {
        window.clearTimeout(timerRef.current);
      }
      timerRef.current = window.setTimeout(() => {
        setCopied(false);
        timerRef.current = null;
      }, resetMs);
      onSuccess?.();
      return true;
    },
    [resetMs],
  );

  return { copied, triggerCopy };
}

export interface CopyFeedbackButtonProps
  extends Omit<ButtonHTMLAttributes<HTMLButtonElement>, "children"> {
  copied: boolean;
  copyLabel: string;
  copiedLabel: string;
  size?: "sm" | "md";
}

/** Button with blur+scale Copy -> Check icon morph and tactile press feedback. */
export function CopyFeedbackButton({
  copied,
  copyLabel,
  copiedLabel,
  size = "sm",
  className,
  type = "button",
  ...rest
}: CopyFeedbackButtonProps) {
  return (
    <button
      type={type}
      className={cn(
        "tactile-press relative inline-flex items-center justify-center gap-xs rounded-md bg-surface-subtle font-ui text-label-md text-on-surface shadow-card hover:bg-surface-hover disabled:cursor-not-allowed disabled:opacity-50",
        "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus",
        size === "sm"
          ? "h-control-sm px-sm"
          : "h-(--component-button-primary-height) px-md",
        className,
      )}
      {...rest}
    >
      <Presence mode="popLayout" initial={false}>
        {copied ? (
          <motion.span
            key="copied"
            initial={{ opacity: 0, scale: 0.9, filter: "blur(3px)" }}
            animate={{ opacity: 1, scale: 1, filter: "blur(0px)" }}
            exit={{ opacity: 0, scale: 0.9, filter: "blur(3px)" }}
            transition={{ duration: 0.15, ease: EASE_OUT_QUINT }}
            className="inline-flex items-center gap-xs text-accent"
          >
            <Check
              aria-hidden="true"
              className="size-(--component-icon-sm-size) shrink-0"
            />
            <span>{copiedLabel}</span>
          </motion.span>
        ) : (
          <motion.span
            key="copy"
            initial={{ opacity: 0, scale: 0.9, filter: "blur(3px)" }}
            animate={{ opacity: 1, scale: 1, filter: "blur(0px)" }}
            exit={{ opacity: 0, scale: 0.9, filter: "blur(3px)" }}
            transition={{ duration: 0.15, ease: EASE_OUT_QUINT }}
            className="inline-flex items-center gap-xs"
          >
            <Copy
              aria-hidden="true"
              className="size-(--component-icon-sm-size) shrink-0"
            />
            <span>{copyLabel}</span>
          </motion.span>
        )}
      </Presence>
    </button>
  );
}
