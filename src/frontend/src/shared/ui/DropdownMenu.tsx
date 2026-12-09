import { useState, type ReactNode } from "react";
import * as DropdownMenuPrimitive from "@radix-ui/react-dropdown-menu";
import { motion } from "motion/react";
import {
  POPOVER_ENTER_TRANSITION,
  POPOVER_EXIT_TRANSITION,
  Presence,
} from "./MotionPrimitives";

export interface MenuAction {
  label: string;
  onSelect?: () => void;
  disabled?: boolean;
}

export function DropdownMenu({
  trigger,
  items,
  ariaLabel,
}: {
  trigger: ReactNode;
  items: MenuAction[];
  ariaLabel: string;
}) {
  const [open, setOpen] = useState(false);

  return (
    <DropdownMenuPrimitive.Root open={open} onOpenChange={setOpen}>
      <DropdownMenuPrimitive.Trigger asChild>
        {trigger}
      </DropdownMenuPrimitive.Trigger>
      <Presence>
        {open ? (
          <DropdownMenuPrimitive.Portal forceMount>
            <DropdownMenuPrimitive.Content
              forceMount
              asChild
              aria-label={ariaLabel}
              sideOffset={6}
            >
              <motion.div
                key="dropdown-menu-content"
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
                    "var(--radix-dropdown-menu-content-transform-origin)",
                }}
                className="z-50 min-w-menu rounded-lg bg-surface-raised p-xs text-on-surface shadow-lg focus:outline-none"
              >
                {items.map((item) => (
                  <DropdownMenuPrimitive.Item
                    key={item.label}
                    disabled={item.disabled}
                    onSelect={item.onSelect}
                    className="cursor-default select-none rounded-md px-md py-sm font-ui text-body-sm outline-none transition-colors duration-100 data-[highlighted]:bg-surface-hover data-[disabled]:opacity-50"
                  >
                    {item.label}
                  </DropdownMenuPrimitive.Item>
                ))}
              </motion.div>
            </DropdownMenuPrimitive.Content>
          </DropdownMenuPrimitive.Portal>
        ) : null}
      </Presence>
    </DropdownMenuPrimitive.Root>
  );
}
