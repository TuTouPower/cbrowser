import * as SwitchPrimitive from "@radix-ui/react-switch";
import { cn } from "./cn";

export interface SwitchProps {
  checked: boolean;
  onCheckedChange: (checked: boolean) => void;
  label: string;
  disabled?: boolean;
  className?: string;
}

export function Switch({
  checked,
  onCheckedChange,
  label,
  disabled,
  className,
}: SwitchProps) {
  return (
    <SwitchPrimitive.Root
      checked={checked}
      onCheckedChange={onCheckedChange}
      disabled={disabled}
      aria-label={label}
      className={cn(
        "tactile-press relative inline-flex h-(--component-switch-height) w-(--component-switch-width) shrink-0 cursor-pointer items-center rounded-full bg-surface-subtle shadow-card",
        "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus disabled:cursor-not-allowed disabled:opacity-50",
        "data-[state=checked]:bg-accent",
        className,
      )}
    >
      <SwitchPrimitive.Thumb
        style={{
          transition: "transform var(--spring-snappy)",
        }}
        className="block size-(--component-switch-size) translate-x-(--spacing-2xs) rounded-full bg-surface-raised shadow-pill data-[state=checked]:translate-x-[calc(var(--component-switch-width)_-_var(--component-switch-size)_-_var(--spacing-2xs))]"
      />
    </SwitchPrimitive.Root>
  );
}
