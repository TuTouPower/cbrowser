import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { motion } from "motion/react";
import { X } from "lucide-react";
import { EASE_OUT_QUINT, Presence, SPRING_SNAPPY } from "./MotionPrimitives";

const DEFAULT_TOAST_DURATION_MS = 4000;

interface ToastApi {
  show: (message: string, durationMs?: number) => void;
  dismiss: () => void;
}

interface ToastState {
  readonly message: string;
  readonly durationMs: number;
}

const ToastContext = createContext<ToastApi | null>(null);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [toast, setToast] = useState<ToastState | null>(null);

  const show = useCallback((next: string, durationMs = DEFAULT_TOAST_DURATION_MS) => {
    setToast({
      message: next,
      durationMs: durationMs > 0 ? durationMs : DEFAULT_TOAST_DURATION_MS,
    });
  }, []);
  const dismiss = useCallback(() => setToast(null), []);

  useEffect(() => {
    if (!toast) return;
    const timer = window.setTimeout(() => setToast(null), toast.durationMs);
    return () => window.clearTimeout(timer);
  }, [toast]);

  const api = useMemo(() => ({ show, dismiss }), [show, dismiss]);

  return (
    <ToastContext.Provider value={api}>
      {children}
      <div
        data-testid="toast-viewport"
        role="region"
        aria-label="Notifications"
        className="pointer-events-none fixed bottom-lg right-lg z-[60] flex flex-col gap-sm"
      >
        <Presence>
          {toast !== null ? (
            <motion.div
              key="active-toast"
              layout="position"
              data-testid="toast-item"
              role="status"
              aria-live="polite"
              initial={{ opacity: 0, y: 10, scale: 0.96, filter: "blur(3px)" }}
              animate={{ opacity: 1, y: 0, scale: 1, filter: "blur(0px)" }}
              exit={{
                opacity: 0,
                y: 6,
                scale: 0.97,
                filter: "blur(2px)",
                transition: { duration: 0.13, ease: EASE_OUT_QUINT },
              }}
              transition={SPRING_SNAPPY}
              className="pointer-events-auto flex items-center gap-md rounded-lg bg-surface-raised px-md py-sm font-ui text-body-sm text-on-surface shadow-lg"
            >
              <span className="text-pretty">{toast.message}</span>
              <button
                type="button"
                aria-label="Dismiss notification"
                onClick={dismiss}
                className="tactile-press rounded-sm p-xs text-on-surface-muted hover:bg-surface-hover hover:text-on-surface focus-visible:outline-2 focus-visible:outline-focus"
              >
                <X
                  aria-hidden="true"
                  className="size-(--component-icon-sm-size) shrink-0"
                />
              </button>
            </motion.div>
          ) : null}
        </Presence>
      </div>
    </ToastContext.Provider>
  );
}

export function useToast(): ToastApi {
  const context = useContext(ToastContext);
  if (!context) throw new Error("useToast must be used within ToastProvider");
  return context;
}
