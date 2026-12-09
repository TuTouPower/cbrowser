import { useState, type JSX } from "react";
import { motion } from "motion/react";
import { useI18n } from "../../i18n";
import {
  Button,
  EASE_OUT_QUINT,
  Presence,
  SPRING_SNAPPY,
} from "../../shared/ui";
import { SESS_FOCUS_EXIT, SESS_FOCUS_TOOLBAR } from "./session_keys";

export interface FocusModeToolbarProps {
  onExit: () => void;
}

const HOTZONE_ID = "sess-focus-hotzone";

export function FocusModeToolbar(props: FocusModeToolbarProps): JSX.Element {
  const { onExit } = props;
  const { t } = useI18n();
  const [visible, setVisible] = useState(false);

  return (
    <div
      className="fixed left-none right-none top-none z-50"
      onMouseLeave={() => setVisible(false)}
    >
      <div
        data-testid={HOTZONE_ID}
        aria-hidden="true"
        className="h-(--spacing-sm) w-full"
        onMouseEnter={() => setVisible(true)}
        onMouseMove={() => setVisible(true)}
      />
      <Presence>
        {visible ? (
          <motion.div
            key="focus-toolbar"
            data-testid={SESS_FOCUS_TOOLBAR}
            initial={{ opacity: 0, y: -8, scale: 0.97, filter: "blur(3px)" }}
            animate={{ opacity: 1, y: 0, scale: 1, filter: "blur(0px)" }}
            exit={{
              opacity: 0,
              y: -6,
              scale: 0.97,
              filter: "blur(2px)",
              transition: { duration: 0.12, ease: EASE_OUT_QUINT },
            }}
            transition={SPRING_SNAPPY}
            className="flex justify-center px-md pb-sm"
          >
            <div className="flex items-center gap-sm rounded-lg bg-surface-raised px-md py-sm shadow-lg">
              <span className="font-ui text-label-md text-on-surface-muted">
                {t("sessFocus")}
              </span>
              <Button
                size="sm"
                data-testid={SESS_FOCUS_EXIT}
                aria-label={t("sessFocusExit")}
                onMouseDown={(event) => event.stopPropagation()}
                onClick={onExit}
              >
                {t("sessFocusExit")}
              </Button>
            </div>
          </motion.div>
        ) : null}
      </Presence>
    </div>
  );
}
