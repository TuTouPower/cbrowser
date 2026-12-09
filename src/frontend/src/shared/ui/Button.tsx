import type { ButtonHTMLAttributes, ReactNode, Ref } from "react";
import { cn } from "./cn";

export type ButtonVariant =
  | "primary"
  | "secondary"
  | "ghost"
  | "danger"
  | "connect"
  | "stop";

const VARIANTS: Record<ButtonVariant, string> = {
  primary: "bg-accent text-on-accent shadow-pill hover:opacity-95",
  secondary: "bg-surface-subtle text-on-surface shadow-card hover:bg-surface-hover",
  ghost: "bg-surface text-on-surface hover:bg-surface-hover",
  danger: "bg-danger text-on-accent shadow-pill hover:opacity-95",
  connect: "bg-accent text-on-accent shadow-pill hover:opacity-95",
  stop: "bg-danger text-on-accent shadow-pill hover:opacity-95",
};

const FOCUS =
  "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus";

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: "md" | "sm";
  children: ReactNode;
  ref?: Ref<HTMLButtonElement>;
}

export function Button({
  variant = "secondary",
  size = "md",
  type = "button",
  className,
  children,
  ref,
  ...rest
}: ButtonProps) {
  return (
    <button
      ref={ref}
      type={type}
      className={cn(
        "tactile-press inline-flex select-none items-center justify-center gap-sm rounded-md font-ui text-label-md",
        size === "sm"
          ? "h-control-sm px-sm"
          : "h-(--component-button-primary-height) px-md",
        VARIANTS[variant],
        "disabled:cursor-not-allowed disabled:opacity-50",
        FOCUS,
        className,
      )}
      {...rest}
    >
      {children}
    </button>
  );
}

export type IconButtonVariant = "ghost" | "danger" | "warning";

const ICON_VARIANTS: Record<IconButtonVariant, string> = {
  ghost: "bg-surface text-on-surface hover:bg-surface-hover",
  danger:
    "bg-surface text-danger hover:bg-danger-soft focus-visible:outline-danger",
  warning:
    "bg-surface text-warning hover:bg-warning-soft focus-visible:outline-warning",
};

export interface IconButtonProps
  extends ButtonHTMLAttributes<HTMLButtonElement> {
  label: string;
  children: ReactNode;
  variant?: IconButtonVariant;
  ref?: Ref<HTMLButtonElement>;
}

export function IconButton({
  label,
  variant = "ghost",
  type = "button",
  className,
  children,
  ref,
  ...rest
}: IconButtonProps) {
  return (
    <button
      ref={ref}
      type={type}
      aria-label={label}
      className={cn(
        "tactile-press inline-flex h-(--component-icon-button-height) w-(--component-icon-button-width) shrink-0 select-none items-center justify-center rounded-md disabled:cursor-not-allowed disabled:opacity-50",
        ICON_VARIANTS[variant],
        FOCUS,
        className,
      )}
      {...rest}
    >
      {children}
    </button>
  );
}
