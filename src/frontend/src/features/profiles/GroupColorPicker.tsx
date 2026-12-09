import { useId } from "react";
import { motion } from "motion/react";
import { Check } from "lucide-react";
import { useI18n } from "../../i18n";
import type { GroupResponse } from "../../shared/api/types";
import {
  EASE_OUT_QUINT,
  SPRING_SNAPPY,
  cn,
  type GroupHue,
} from "../../shared/ui";

const HUES: GroupHue[] = [
  "slate",
  "blue",
  "teal",
  "green",
  "amber",
  "orange",
  "red",
  "violet",
];

const HUE_CLASSES: Record<GroupHue, string> = {
  slate: "bg-group-slate",
  blue: "bg-group-blue",
  teal: "bg-group-teal",
  green: "bg-group-green",
  amber: "bg-group-amber",
  orange: "bg-group-orange",
  red: "bg-group-red",
  violet: "bg-group-violet",
};

export function GroupColorPicker({
  value,
  onChange,
}: {
  value: GroupResponse["color"];
  onChange: (color: GroupResponse["color"]) => void;
}) {
  const { t } = useI18n();
  const pickerId = useId();
  return (
    <div
      role="group"
      aria-label={t("groupColorPalette")}
      data-testid="group-color-picker"
      className="flex flex-wrap items-center gap-xs"
    >
      {HUES.map((hue) => {
        const selected = value === hue;
        return (
          <button
            key={hue}
            type="button"
            aria-label={hue}
            aria-pressed={selected}
            data-testid={`group-color-${hue}`}
            onClick={() => onChange(hue)}
            className={cn(
              "tactile-press relative inline-flex h-swatch w-swatch shrink-0 items-center justify-center rounded-full shadow-pill focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-focus",
              HUE_CLASSES[hue],
            )}
          >
            {selected ? (
              <>
                <motion.span
                  layoutId={`${pickerId}-swatch-ring`}
                  transition={SPRING_SNAPPY}
                  className="pointer-events-none absolute inset-none rounded-full border-2 border-on-surface"
                />
                <motion.span
                  initial={{ opacity: 0, scale: 0.7 }}
                  animate={{ opacity: 1, scale: 1 }}
                  transition={{ duration: 0.14, ease: EASE_OUT_QUINT }}
                  className="relative z-10 inline-flex"
                >
                  <Check
                    aria-hidden="true"
                    className="size-(--component-icon-xs-size) shrink-0 text-on-accent"
                  />
                </motion.span>
              </>
            ) : null}
          </button>
        );
      })}
    </div>
  );
}
