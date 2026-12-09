import { useRef, useState } from "react";
import { motion } from "motion/react";
import {
  Banner,
  Button,
  Dialog,
  Presence,
  SPRING_SNAPPY,
  SmoothHeight,
} from "../../shared/ui";
import { useI18n } from "../../i18n";
import { useApiClient } from "../../shared/api/client_context";
import { newIdempotencyKey } from "../../shared/api/client";
import type {
  ProfileCreateRequest,
  ProfileUpdateRequest,
} from "../../shared/api/types";
import {
  useCreateProfileMutation,
  useSetDesiredStateMutation,
} from "./useProfilesQuery";
import { ProfileForm } from "./ProfileForm";
import { useDesktopCapabilities } from "../desktop/useDesktopCapabilities";

export function ProfileCreateDialog({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const { t } = useI18n();
  const client = useApiClient();
  const capabilities = useDesktopCapabilities();
  // t056 A23: the idempotency key binds to this dialog's draft, not to
  // one mutate call.  It is minted once (lazily, at the first submit),
  // survives close/reopen, and is cleared only when the create succeeds
  // — so a resubmit after a lost response replays the first create
  // instead of creating a second Profile.
  const createActionKeyRef = useRef<string | null>(null);
  const getOrMintCreateKey = () => {
    if (createActionKeyRef.current === null) {
      createActionKeyRef.current = newIdempotencyKey();
    }
    return createActionKeyRef.current;
  };
  const createMutation = useCreateProfileMutation(client, {
    keySource: getOrMintCreateKey,
  });
  const setDesiredStateMutation = useSetDesiredStateMutation(client);
  const [createError, setCreateError] = useState<string | null>(null);
  // P1-F: 创建成功 + 启动失败后记住 created.id，主按钮切“重试启动/关闭”，
  // 重试只调 setDesiredState，不再重复 create（同名 409/改名多建消失）。
  const [createdId, setCreatedId] = useState<string | null>(null);
  // t056 A23: the in-flight guard is a synchronous ref, not the (async)
  // isPending render state — two submits landing before React re-renders
  // must still create only once.
  const submitLockRef = useRef(false);
  // P1-13: pending 合并禁用，防双击重复创建。
  const isPending =
    createMutation.isPending || setDesiredStateMutation.isPending;

  const handleOpenChange = (nextOpen: boolean) => {
    if (nextOpen) {
      setCreateError(null);
      setCreatedId(null);
    } else {
      setCreatedId(null);
    }
    onOpenChange(nextOpen);
  };

  const handleClose = () => {
    setCreateError(null);
    setCreatedId(null);
    onOpenChange(false);
  };

  const handleRetryStart = async () => {
    if (!createdId) return;
    setCreateError(null);
    try {
      await setDesiredStateMutation.mutateAsync({
        id: createdId,
        state: "running",
      });
    } catch (err) {
      const reason = err instanceof Error ? err.message : String(err);
      setCreateError(
        t("profileCreateStartFailed", { id: createdId, error: reason }),
      );
      return;
    }
    setCreateError(null);
    setCreatedId(null);
    onOpenChange(false);
  };

  const handleSubmit = async (
    values: ProfileCreateRequest | ProfileUpdateRequest,
  ) => {
    // t056 A23: synchronous in-flight guard — the disabled button alone
    // cannot cover two submits landing before the next render.
    if (submitLockRef.current) return;
    submitLockRef.current = true;
    try {
      setCreateError(null);
      const { __startAfterCreate, ...createData } =
        values as ProfileCreateRequest & { __startAfterCreate?: boolean };
      let created;
      try {
        created = await createMutation.mutateAsync(
          createData as ProfileCreateRequest,
        );
      } catch (err) {
        const reason =
          err instanceof Error
            ? err.message
            : String(err ?? t("failedToCreateProfile"));
        setCreateError(`${t("failedToCreateProfile")}: ${reason}`);
        return;
      }
      // The create succeeded: this draft's key is spent.  A later create
      // is a new logical creation and mints a fresh key.
      createActionKeyRef.current = null;
      if (__startAfterCreate) {
        try {
          await setDesiredStateMutation.mutateAsync({
            id: created.id,
            state: "running",
          });
        } catch (err) {
          // P1-F: 错误文案入 i18n，记住 id 切重试，不关窗。
          const reason = err instanceof Error ? err.message : String(err);
          setCreatedId(created.id);
          setCreateError(
            t("profileCreateStartFailed", { id: created.id, error: reason }),
          );
          return;
        }
      }
      setCreateError(null);
      setCreatedId(null);
      onOpenChange(false);
    } finally {
      submitLockRef.current = false;
    }
  };

  return (
    <Dialog
      trigger={<span />}
      title={t("envNew")}
      open={open}
      onOpenChange={handleOpenChange}
      size="lg"
    >
      <div data-testid="env-new-dialog" className="flex flex-col gap-md">
        <SmoothHeight>
          <Presence initial={false}>
            {createError ? (
              <motion.div
                key="create-error"
                initial={{ opacity: 0, y: -4 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -4 }}
                transition={SPRING_SNAPPY}
              >
                <Banner tone="danger" testId="env-new-error">
                  {createError}
                </Banner>
              </motion.div>
            ) : null}
          </Presence>
        </SmoothHeight>
        {createdId ? (
          <div className="flex justify-end gap-sm">
            <Button
              data-testid="env-new-retry-start"
              variant="primary"
              disabled={isPending}
              onClick={() => void handleRetryStart()}
            >
              {t("profileCreateRetryStart")}
            </Button>
            <Button
              data-testid="env-new-close"
              variant="secondary"
              onClick={handleClose}
            >
              {t("profileCreateClose")}
            </Button>
          </div>
        ) : (
          <ProfileForm
            mode="create"
            onSubmit={handleSubmit}
            submitLabel={t("formCreate")}
            isPending={isPending}
            runnablePlatforms={capabilities.runnable_platforms}
          />
        )}
      </div>
    </Dialog>
  );
}
