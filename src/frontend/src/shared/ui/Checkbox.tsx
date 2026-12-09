import * as CheckboxPrimitive from "@radix-ui/react-checkbox";
import { motion } from "motion/react";
import { Check } from "lucide-react";
import { EASE_OUT_QUINT } from "./MotionPrimitives";
import { cn } from "./cn";

export interface CheckboxProps {
  checked: boolean;
  onCheckedChange: (checked: boolean) => void;
  label: string;
  disabled?: boolean;
  className?: string;
}

export function Checkbox({
  checked,
  onCheckedChange,
  label,
  disabled,
  className,
}: CheckboxProps) {
  return (
    <CheckboxPrimitive.Root
      checked={checked}
      onCheckedChange={(value) => onCheckedChange(value === true)}
      disabled={disabled}
      aria-label={label}
      className={cn(
        "tactile-press inline-flex size-(--component-checkbox-size) shrink-0 items-center justify-center rounded-sm border border-outline-strong bg-surface text-on-accent shadow-pill",
        "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus disabled:opacity-50",
        "data-[state=checked]:border-accent data-[state=checked]:bg-accent",
        className,
      )}
    >
      <CheckboxPrimitive.Indicator asChild>
        <motion.span
          initial={{ opacity: 0, scale: 0.75 }}
          animate={{ opacity: 1, scale: 1 }}
          transition={{ duration: 0.14, ease: EASE_OUT_QUINT }}
          className="inline-flex items-center justify-center"
        >
          <Check
            aria-hidden="true"
            className="size-(--component-icon-xs-size) shrink-0"
          />
        </motion.span>
      </CheckboxPrimitive.Indicator>
    </CheckboxPrimitive.Root>
  );
}
