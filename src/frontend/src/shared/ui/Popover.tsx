import type { ReactNode } from "react";
import * as PopoverPrimitive from "@radix-ui/react-popover";
import { motion } from "motion/react";
import { preventDismissWhileImeComposing } from "./Input";
import {
  POPOVER_ENTER_TRANSITION,
  POPOVER_EXIT_TRANSITION,
  Presence,
  useControllableOpen,
} from "./MotionPrimitives";
import { cn } from "./cn";

export function Popover({
  trigger,
  children,
  ariaLabel,
  contentClassName,
  open,
  onOpenChange,
}: {
  trigger: ReactNode;
  children: ReactNode;
  ariaLabel: string;
  contentClassName?: string;
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
}) {
  const [isOpen, setIsOpen] = useControllableOpen(open, false, onOpenChange);

  return (
    <PopoverPrimitive.Root open={isOpen} onOpenChange={setIsOpen}>
      <PopoverPrimitive.Trigger asChild>{trigger}</PopoverPrimitive.Trigger>
      <Presence>
        {isOpen ? (
          <PopoverPrimitive.Portal forceMount>
            <PopoverPrimitive.Content
              forceMount
              asChild
              aria-label={ariaLabel}
              sideOffset={6}
              onEscapeKeyDown={preventDismissWhileImeComposing}
            >
              <motion.div
                key="popover-content"
                initial={{ opacity: 0, scale: 0.96, filter: "blur(4px)" }}
                animate={{
                  opacity: 1,
                  scale: 1,
                  filter: "blur(0px)",
                  transition: POPOVER_ENTER_TRANSITION,
                }}
                exit={{
                  opacity: 0,
                  scale: 0.97,
                  filter: "blur(3px)",
                  transition: POPOVER_EXIT_TRANSITION,
                }}
                style={{
                  transformOrigin:
                    "var(--radix-popover-content-transform-origin)",
                }}
                className={cn(
                  "z-50 flex max-h-available-height w-(--component-popover-width) flex-col overflow-hidden rounded-lg bg-surface-raised p-md text-on-surface shadow-lg focus:outline-none",
                  contentClassName,
                )}
              >
                {children}
              </motion.div>
            </PopoverPrimitive.Content>
          </PopoverPrimitive.Portal>
        ) : null}
      </Presence>
    </PopoverPrimitive.Root>
  );
}
