import {
  useLayoutEffect,
  useRef,
  useState,
  type ChangeEvent,
  type InputHTMLAttributes,
  type ReactNode,
  type Ref,
} from "react";
import { Search } from "lucide-react";
import { cn } from "./cn";

const FIELD =
  "h-(--component-input-height) w-full rounded-md border border-outline bg-surface px-md font-ui text-body-md text-on-surface placeholder:text-on-surface-subtle focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus disabled:opacity-50";

/** True when a keyboard or input event occurs mid-IME composition (W3C `isComposing`, legacy `229`/`"Process"`, or active composition attribute). */
export function isImeComposing(event: {
  nativeEvent?: object;
  isComposing?: boolean;
  keyCode?: number;
  key?: string;
  target?: EventTarget | null;
}): boolean {
  const native = event.nativeEvent as
    | { isComposing?: boolean; keyCode?: number }
    | undefined;
  const targetComposing =
    event.target instanceof Element &&
    event.target.getAttribute("data-ime-composing") === "true";
  return Boolean(
    event.isComposing ||
      native?.isComposing ||
      native?.keyCode === 229 ||
      event.keyCode === 229 ||
      event.key === "Process" ||
      targetComposing,
  );
}

/**
 * Guard for Radix `DismissableLayer` (`PopoverPrimitive.Content` and
 * `DialogPrimitive.Content`), which listens to `Escape` on `document` in the
 * capture phase before `<input>` `onKeyDown`: cancelling CJK pre-edit must
 * never dismiss an open popover or modal dialog.
 */
export function preventDismissWhileImeComposing(event: KeyboardEvent): void {
  if (
    isImeComposing(event) ||
    document.activeElement?.getAttribute("data-ime-composing") === "true"
  ) {
    event.preventDefault();
  }
}

export interface InputProps extends InputHTMLAttributes<HTMLInputElement> {
  label?: string;
}

export function Input({
  label,
  className,
  id,
  onCompositionStart,
  onCompositionEnd,
  ...rest
}: InputProps) {
  const [composing, setComposing] = useState(false);
  return (
    <input
      id={id}
      aria-label={label}
      data-ime-composing={composing ? "true" : undefined}
      onCompositionStart={(event) => {
        setComposing(true);
        onCompositionStart?.(event);
      }}
      onCompositionEnd={(event) => {
        setComposing(false);
        onCompositionEnd?.(event);
      }}
      className={cn(FIELD, className)}
      {...rest}
    />
  );
}

export interface SearchFieldProps extends InputHTMLAttributes<HTMLInputElement> {
  label: string;
  containerClassName?: string;
  ref?: Ref<HTMLInputElement>;
}

const MAX_PENDING_EMITS = 64;

export function SearchField({
  label,
  className,
  containerClassName,
  ref,
  value,
  onChange,
  onCompositionStart,
  onCompositionEnd,
  onKeyDown,
  ...rest
}: SearchFieldProps) {
  const isControlled = typeof value === "string";
  const [composing, setComposing] = useState(false);
  const [draftValue, setDraftValue] = useState<string>(() =>
    isControlled ? value : "",
  );
  const composingRef = useRef(false);
  const prevObservedValueRef = useRef<string | undefined>(
    isControlled ? value : undefined,
  );
  const pendingEmitsRef = useRef<string[]>([]);
  const lastEmittedRef = useRef<string | undefined>(
    isControlled ? value : undefined,
  );

  // Reconcile genuine external prop resets/assignments (e.g. "Clear filters"
  // or dialog reopen) without clobbering `draftValue` during React Router
  // `startTransition` (`TransitionLane`) lags when `SyncLane` flushes first
  // with the not-yet-updated `value` prop (t132_gen_f001).
  useLayoutEffect(() => {
    if (!isControlled || composing) {
      return;
    }
    if (value === prevObservedValueRef.current) {
      return;
    }
    prevObservedValueRef.current = value;
    const matchIdx = pendingEmitsRef.current.indexOf(value);
    if (matchIdx !== -1) {
      pendingEmitsRef.current.splice(0, matchIdx + 1);
      return;
    }
    pendingEmitsRef.current = [];
    lastEmittedRef.current = value;
    setDraftValue(value);
  }, [isControlled, composing, value]);

  function recordEmittedValue(emitted: string) {
    lastEmittedRef.current = emitted;
    if (!isControlled) return;
    const queue = pendingEmitsRef.current;
    queue.push(emitted);
    if (queue.length > MAX_PENDING_EMITS) {
      queue.splice(0, queue.length - MAX_PENDING_EMITS);
    }
  }

  return (
    <div
      className={cn(
        "flex h-(--component-input-height) items-center gap-sm rounded-md border border-outline bg-surface px-md transition-colors focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-focus",
        containerClassName,
      )}
    >
      <Search
        aria-hidden="true"
        className="size-(--component-icon-md-size) shrink-0 text-on-surface-muted"
      />
      <input
        ref={ref}
        aria-label={label}
        type="search"
        data-ime-composing={composing ? "true" : undefined}
        value={isControlled ? draftValue : value}
        onCompositionStart={(event) => {
          composingRef.current = true;
          setComposing(true);
          onCompositionStart?.(event);
        }}
        onCompositionEnd={(event) => {
          composingRef.current = false;
          setComposing(false);
          const committed = event.currentTarget.value;
          if (isControlled) {
            setDraftValue(committed);
          }
          onCompositionEnd?.(event);
          if (onChange && committed !== lastEmittedRef.current) {
            if (isControlled) {
              prevObservedValueRef.current = value;
            }
            recordEmittedValue(committed);
            onChange(event as unknown as ChangeEvent<HTMLInputElement>);
          }
        }}
        onChange={(event) => {
          const next = event.currentTarget.value;
          if (isControlled) {
            setDraftValue(next);
          }
          if (composingRef.current || isImeComposing(event)) {
            return;
          }
          if (next !== lastEmittedRef.current) {
            recordEmittedValue(next);
            onChange?.(event);
          }
        }}
        onKeyDown={(event) => {
          if (composingRef.current || isImeComposing(event)) {
            if (
              event.key === "Enter" ||
              event.key === "Escape" ||
              event.key === "ArrowDown" ||
              event.key === "ArrowUp" ||
              event.key === "Home" ||
              event.key === "End"
            ) {
              event.stopPropagation();
            }
            return;
          }
          onKeyDown?.(event);
        }}
        className={cn(
          "flex-1 overflow-hidden bg-transparent font-ui text-body-md text-on-surface placeholder:text-on-surface-subtle focus:outline-none disabled:opacity-50",
          className,
        )}
        {...rest}
      />
    </div>
  );
}

export function FieldLabel({
  htmlFor,
  children,
}: {
  htmlFor?: string;
  children: ReactNode;
}) {
  return (
    <label
      htmlFor={htmlFor}
      className="block font-ui text-label-sm text-on-surface-muted"
    >
      {children}
    </label>
  );
}
