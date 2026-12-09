import type { ReactNode } from "react";
import * as DialogPrimitive from "@radix-ui/react-dialog";
import { motion } from "motion/react";
import { X } from "lucide-react";
import { preventDismissWhileImeComposing } from "./Input";
import {
  EASE_OUT_QUINT,
  Presence,
  SPRING_SNAPPY,
  useControllableOpen,
} from "./MotionPrimitives";
import { cn } from "./cn";

export type DialogSize = "sm" | "md" | "lg" | "xl";

const DIALOG_SIZES: Record<DialogSize, string> = {
  sm: "max-w-dialog-sm",
  md: "max-w-dialog",
  lg: "max-w-dialog-lg",
  xl: "max-w-dialog-xl",
};

export function Dialog({
  trigger,
  title,
  children,
  open,
  onOpenChange,
  contentClassName,
  size = "md",
  closeLabel = "Close",
}: {
  trigger: ReactNode;
  title: string;
  children: ReactNode;
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
  contentClassName?: string;
  size?: DialogSize;
  closeLabel?: string;
}) {
  const [isOpen, setIsOpen] = useControllableOpen(open, false, onOpenChange);

  return (
    <DialogPrimitive.Root open={isOpen} onOpenChange={setIsOpen}>
      <DialogPrimitive.Trigger asChild>{trigger}</DialogPrimitive.Trigger>
      <Presence>
        {isOpen ? (
          <DialogPrimitive.Portal forceMount>
            <DialogPrimitive.Overlay forceMount asChild>
              <motion.div
                key="dialog-overlay"
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={{
                  opacity: 0,
                  transition: { duration: 0.14, ease: EASE_OUT_QUINT },
                }}
                transition={{ duration: 0.18, ease: EASE_OUT_QUINT }}
                className="fixed inset-none z-40 bg-overlay"
              />
            </DialogPrimitive.Overlay>
            <DialogPrimitive.Content
              forceMount
              asChild
              aria-modal="true"
              aria-describedby={undefined}
              onEscapeKeyDown={preventDismissWhileImeComposing}
            >
              <motion.div
                key="dialog-content"
                initial={{ opacity: 0, scale: 0.96, y: 6, filter: "blur(4px)" }}
                animate={{ opacity: 1, scale: 1, y: 0, filter: "blur(0px)" }}
                exit={{
                  opacity: 0,
                  scale: 0.97,
                  y: 4,
                  filter: "blur(3px)",
                  transition: { duration: 0.14, ease: EASE_OUT_QUINT },
                }}
                transition={SPRING_SNAPPY}
                className={cn(
                  "fixed left-1/2 top-1/2 z-50 flex max-h-dialog-height w-dialog-width -translate-x-1/2 -translate-y-1/2 flex-col overflow-hidden rounded-xl bg-surface-raised p-lg text-on-surface shadow-xl focus:outline-none",
                  DIALOG_SIZES[size],
                  contentClassName,
                )}
              >
                <DialogPrimitive.Title className="shrink-0 font-ui text-headline-md text-balance">
                  {title}
                </DialogPrimitive.Title>
                <div className="mt-md flex-1 overflow-y-auto">{children}</div>
                <DialogPrimitive.Close asChild>
                  <button
                    type="button"
                    aria-label={closeLabel}
                    className="tactile-press absolute right-md top-md rounded-md p-xs text-on-surface-muted hover:bg-surface-hover hover:text-on-surface focus-visible:outline-2 focus-visible:outline-focus"
                  >
                    <X
                      aria-hidden="true"
                      className="size-(--component-icon-md-size) shrink-0"
                    />
                  </button>
                </DialogPrimitive.Close>
              </motion.div>
            </DialogPrimitive.Content>
          </DialogPrimitive.Portal>
        ) : null}
      </Presence>
    </DialogPrimitive.Root>
  );
}
