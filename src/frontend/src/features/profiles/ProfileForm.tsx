import {
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
} from "react";
import { motion } from "motion/react";
import { AlertCircle, RefreshCw } from "lucide-react";
import {
  Banner,
  Button,
  Checkbox,
  EASE_OUT_QUINT,
  FieldLabel,
  Input,
  Presence,
  SPRING_CRISP,
  SearchableSelect,
  Select,
  SmoothHeight,
  Tooltip,
  type SelectOption,
} from "../../shared/ui";
import { useI18n, type TranslationKey } from "../../i18n";
import { useApiClient } from "../../shared/api/client_context";
import { DEFAULT_PROFILE_CREATE_VALUES } from "../../shared/api/types";
import type {
  GroupResponse,
  ProfileCreateRequest,
  ProfileResponse,
  ProfileUpdateRequest,
  ProxyResponse,
} from "../../shared/api/types";
import {
  useCreateGroupMutation,
  useGroupsQuery,
  useProxiesQuery,
} from "./useProfilesQuery";
import { diffProfileValues } from "./profile_field_diff";
import { ProfileExtensionsSelector } from "./ProfileExtensionsSelector";
import { ProfileNetworkSection } from "./ProfileNetworkSection";

export type ProfileFormValues = ProfileCreateRequest;

export interface ProfileFormProps {
  mode: "create" | "edit";
  initial?: ProfileResponse;
  onSubmit: (
    values: ProfileCreateRequest | ProfileUpdateRequest,
  ) => Promise<void>;
  onSubmitAndRestart?: (values: ProfileUpdateRequest) => Promise<void>;
  submitLabel?: string;
  submitAndRestartLabel?: string;
  isRunning?: boolean;
  isPending?: boolean;
  runnablePlatforms?: readonly string[];
}

const EMPTY_GROUPS: GroupResponse[] = [];
const EMPTY_PROXIES: ProxyResponse[] = [];

function normalizePlatform(value: string | undefined): "windows" | "macos" {
  return value === "macos" ? "macos" : "windows";
}

function normalizeColorScheme(
  value: string | null | undefined,
): "light" | "dark" {
  return value === "dark" ? "dark" : "light";
}

function randomValidSeed(): number {
  return Math.floor(100000 + Math.random() * 900000);
}

function toFormValues(
  initial?: ProfileResponse,
  defaultPlatform?: "windows" | "macos" | null,
): ProfileFormValues {
  if (!initial) {
    const initialLocale = DEFAULT_PROFILE_CREATE_VALUES.locale ?? "en-US";
    const platform = defaultPlatform ?? "windows";
    return {
      name: "",
      ...DEFAULT_PROFILE_CREATE_VALUES,
      fingerprint_platform: platform,
      screen_width:
        platform === "macos"
          ? 1440
          : DEFAULT_PROFILE_CREATE_VALUES.screen_width,
      screen_height:
        platform === "macos"
          ? 900
          : DEFAULT_PROFILE_CREATE_VALUES.screen_height,
      locale: initialLocale,
      fingerprint_seed:
        DEFAULT_PROFILE_CREATE_VALUES.fingerprint_seed ?? randomValidSeed(),
    };
  }
  return {
    name: initial.name,
    fingerprint_seed: initial.fingerprint_seed,
    group_id: initial.group_id ?? null,
    proxy_id: initial.proxy_id ?? null,
    timezone: initial.timezone ?? null,
    locale: initial.locale ?? null,
    screen_width: initial.screen_width,
    screen_height: initial.screen_height,
    clipboard_sync: initial.clipboard_sync,
    color_scheme: normalizeColorScheme(initial.color_scheme),
    fingerprint_platform: normalizePlatform(initial.fingerprint_platform),
    allow_extensions: initial.allow_extensions ?? false,
    extension_ids: initial.extension_ids ?? [],
    set_google_default: initial.set_google_default,
    capture_preview: initial.capture_preview,
    disable_idle_sleep: initial.disable_idle_sleep,
    restore_session: initial.restore_session,
    mute_audio: initial.mute_audio,
    notes: initial.notes ?? null,
    sort_order: initial.sort_order,
  };
}

function Row({
  label,
  hint,
  children,
}: {
  label: string;
  hint?: ReactNode;
  children: ReactNode;
}) {
  return (
    <div className="relative flex flex-1 flex-col gap-xs">
      <div className="flex items-center gap-xs">
        <FieldLabel>{label}</FieldLabel>
        {hint}
      </div>
      {children}
    </div>
  );
}

function BoolRow({
  label,
  help,
  checked,
  onChange,
}: {
  label: string;
  help?: string;
  checked: boolean;
  onChange: (checked: boolean) => void;
}) {
  return (
    <div className="flex items-center gap-sm py-xs font-ui text-body-sm text-on-surface">
      <label className="flex cursor-pointer items-center gap-sm">
        <Checkbox checked={checked} onCheckedChange={onChange} label={label} />
        <span>{label}</span>
      </label>
      {help ? <FieldHelp field={label} text={help} /> : null}
    </div>
  );
}

function FieldHelp({ field, text }: { field: string; text: string }) {
  const { t } = useI18n();
  return (
    <Tooltip content={text}>
      <button
        type="button"
        aria-label={t("formShowHelp", { field })}
        className="tactile-press inline-flex shrink-0 cursor-help items-center rounded-sm text-on-surface-muted hover:text-on-surface focus-visible:outline-2 focus-visible:outline-focus"
      >
        <AlertCircle
          aria-hidden="true"
          className="size-(--component-icon-sm-size) shrink-0"
        />
      </button>
    </Tooltip>
  );
}

function Section({
  title,
  columns = 3,
  children,
}: {
  title: string;
  columns?: 2 | 3;
  children: ReactNode;
}) {
  const gridClass =
    columns === 2
      ? "grid grid-cols-1 gap-md @[24rem]:grid-cols-2"
      : "grid grid-cols-1 gap-md @[24rem]:grid-cols-2 @[36rem]:grid-cols-3";
  return (
    <section className="flex flex-col gap-md rounded-lg bg-surface p-lg shadow-card">
      <h2 className="font-ui text-headline-md text-balance text-on-surface">
        {title}
      </h2>
      <div className={gridClass}>{children}</div>
    </section>
  );
}

const ADVANCED_BOOL_FIELDS: Array<{
  key: keyof ProfileFormValues;
  labelKey: TranslationKey;
  helpKey: TranslationKey;
}> = [
  {
    key: "clipboard_sync",
    labelKey: "formClipboardSync",
    helpKey: "formClipboardSyncHelp",
  },
  {
    key: "set_google_default",
    labelKey: "formSetGoogleDefault",
    helpKey: "formSetGoogleDefaultHelp",
  },
  {
    key: "restore_session",
    labelKey: "formRestoreSession",
    helpKey: "formRestoreSessionHelp",
  },
  {
    key: "mute_audio",
    labelKey: "formMuteAudio",
    helpKey: "formMuteAudioHelp",
  },
  {
    key: "capture_preview",
    labelKey: "formCapturePreview",
    helpKey: "formCapturePreviewHelp",
  },
  {
    key: "disable_idle_sleep",
    labelKey: "formDisableIdleSleep",
    helpKey: "formDisableIdleSleepHelp",
  },
];

export function ProfileForm({
  mode,
  initial,
  onSubmit,
  onSubmitAndRestart,
  submitLabel,
  submitAndRestartLabel,
  isRunning = false,
  isPending = false,
  runnablePlatforms,
}: ProfileFormProps) {
  const { t } = useI18n();
  const client = useApiClient();
  const { data: groupsData } = useGroupsQuery(client);
  const { data: proxiesData } = useProxiesQuery(client);
  const createGroupMutation = useCreateGroupMutation(client);

  const groups = groupsData ?? EMPTY_GROUPS;
  const proxies = proxiesData ?? EMPTY_PROXIES;

  const lockedCreatePlatform =
    mode === "create" &&
    runnablePlatforms !== undefined &&
    runnablePlatforms.length === 1 &&
    (runnablePlatforms[0] === "macos" || runnablePlatforms[0] === "windows")
      ? runnablePlatforms[0]
      : null;

  const platformTouched = useRef(false);
  const [values, setValues] = useState<ProfileFormValues>(() =>
    toFormValues(initial, lockedCreatePlatform),
  );
  useEffect(() => {
    if (
      mode !== "create" ||
      lockedCreatePlatform === null ||
      platformTouched.current
    ) {
      return;
    }
    setValues((prev) =>
      prev.fingerprint_platform === lockedCreatePlatform
        ? prev
        : ({
            ...prev,
            fingerprint_platform: lockedCreatePlatform,
            screen_width:
              lockedCreatePlatform === "macos" ? 1440 : prev.screen_width,
            screen_height:
              lockedCreatePlatform === "macos" ? 900 : prev.screen_height,
          } as ProfileFormValues),
    );
  }, [lockedCreatePlatform, mode]);
  const baselineRef = useRef<ProfileFormValues>(
    toFormValues(initial, lockedCreatePlatform),
  );
  useEffect(() => {
    baselineRef.current = toFormValues(initial, lockedCreatePlatform);
  }, [initial?.id, initial?.current_config_version, initial?.updated_at]);

  const intentRef = useRef<"create" | "create-start" | "save" | "save-restart">(
    mode === "create" ? "create" : "save",
  );
  const [showErrors, setShowErrors] = useState(false);
  const [creatingGroup, setCreatingGroup] = useState(false);
  const [newGroupName, setNewGroupName] = useState("");
  const [groupError, setGroupError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [reseedSpins, setReseedSpins] = useState(0);
  const submitDisabled = submitting || isPending;

  const setField = <K extends keyof ProfileFormValues>(
    key: K,
    value: ProfileFormValues[K],
  ) => {
    setValues((prev) => ({ ...prev, [key]: value }) as ProfileFormValues);
  };

  const platform = normalizePlatform(values.fingerprint_platform);

  const groupOptions: SelectOption[] = [
    { value: "__none__", label: t("envUngrouped") },
    ...groups.map((item) => ({ value: item.id, label: item.name })),
    { value: "__create_group__", label: t("formNewGroup") },
  ];
  const platformOptions: SelectOption[] = [
    { value: "windows", label: t("formPlatformWindows") },
    { value: "macos", label: t("formPlatformMacos") },
  ];
  const colorSchemeOptions: SelectOption[] = [
    { value: "light", label: t("formColorLight") },
    { value: "dark", label: t("formColorDark") },
  ];

  const submitValues = async () => {
    if (submitDisabled) return;
    if (!values.name.trim()) {
      setShowErrors(true);
      return;
    }
    setShowErrors(false);
    setSubmitting(true);
    try {
      const intent = intentRef.current;
      intentRef.current = mode === "create" ? "create" : "save";
      if (mode === "edit") {
        const diff = diffProfileValues(values, baselineRef.current);
        if (intent === "save-restart" && onSubmitAndRestart) {
          await onSubmitAndRestart(diff);
        } else {
          await onSubmit(diff);
        }
        return;
      }
      const start = intent === "create-start";
      const payload: ProfileCreateRequest = start
        ? Object.assign({}, values, { __startAfterCreate: true })
        : values;
      await onSubmit(payload);
    } finally {
      setSubmitting(false);
    }
  };

  const handleSubmit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    intentRef.current = mode === "create" ? "create" : "save";
    void submitValues();
  };

  const nameInvalid = !values.name.trim();
  const showSaveAndRestart = mode === "edit" && Boolean(onSubmitAndRestart);

  return (
    <form
      id="profile-form"
      data-testid="profile-form"
      onSubmit={handleSubmit}
      className="@container flex flex-col gap-md"
    >
      <Section title={t("formSectionBasic")} columns={3}>
        <Row label={t("formName")}>
          <Input
            data-testid="profile-form-name"
            aria-label={t("formName")}
            value={values.name}
            onChange={(event) => setField("name", event.target.value)}
          />
          <SmoothHeight>
            <Presence initial={false}>
              {showErrors && nameInvalid ? (
                <motion.p
                  key="name-error"
                  data-testid="profile-form-name-error"
                  initial={{ opacity: 0, y: -3 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, y: -3 }}
                  transition={{ duration: 0.14, ease: EASE_OUT_QUINT }}
                  className="font-ui text-label-sm text-danger"
                >
                  {t("formNameRequired")}
                </motion.p>
              ) : null}
            </Presence>
          </SmoothHeight>
        </Row>
        <Row label={t("formGroup")}>
          <div data-testid="profile-form-group">
            <SearchableSelect
              value={values.group_id ?? "__none__"}
              onValueChange={(value) => {
                if (value === "__create_group__") {
                  setCreatingGroup(true);
                  return;
                }
                setField("group_id", value === "__none__" ? null : value);
              }}
              options={groupOptions}
              ariaLabel={t("formGroup")}
              searchPlaceholder={t("searchGroups")}
              noResultsLabel={t("noMatchingGroups")}
              className="w-full"
            />
          </div>
          <SmoothHeight>
            <div className="flex flex-col gap-xs">
              {creatingGroup && (
                <div className="flex items-center gap-sm pt-xs">
                  <Input
                    aria-label={t("formNewGroup")}
                    value={newGroupName}
                    onChange={(event) => {
                      setNewGroupName(event.target.value);
                      setGroupError(null);
                    }}
                  />
                  <Button
                    disabled={createGroupMutation.isPending}
                    onClick={async () => {
                      const name = newGroupName.trim();
                      if (!name) {
                        setGroupError(t("formNameRequired"));
                        return;
                      }
                      setGroupError(null);
                      try {
                        const created = await createGroupMutation.mutateAsync({
                          name,
                          color: "slate",
                          sort_order: 0,
                        });
                        setField("group_id", created.id);
                        setCreatingGroup(false);
                        setNewGroupName("");
                      } catch (err: unknown) {
                        setGroupError(
                          err instanceof Error
                            ? err.message
                            : t("failedToCreateGroup"),
                        );
                      }
                    }}
                  >
                    {t("groupSave")}
                  </Button>
                </div>
              )}
              {groupError && (
                <Banner tone="danger" testId="profile-form-group-error">
                  {groupError}
                </Banner>
              )}
            </div>
          </SmoothHeight>
        </Row>
        <Row label={t("formNotes")}>
          <Input
            data-testid="profile-form-notes"
            aria-label={t("formNotes")}
            value={values.notes ?? ""}
            onChange={(event) => setField("notes", event.target.value)}
          />
        </Row>
      </Section>

      <ProfileNetworkSection
        values={values}
        setValues={setValues}
        proxies={proxies}
        effectiveTimezone={initial?.effective_timezone ?? null}
        timezoneSource={initial?.timezone_source ?? null}
      />

      <Section title={t("formSectionFingerprint")} columns={2}>
        <Row label={t("formPlatform")}>
          <div data-testid="profile-form-platform">
            <Select
              value={platform}
              onValueChange={(value) => {
                platformTouched.current = true;
                const nextPlatform = normalizePlatform(value);
                setValues((prev) => {
                  const isDefaultResolution =
                    (prev.screen_width === 1920 &&
                      prev.screen_height === 1080) ||
                    (prev.screen_width === 1440 && prev.screen_height === 900);
                  return {
                    ...prev,
                    fingerprint_platform: nextPlatform,
                    screen_width: isDefaultResolution
                      ? nextPlatform === "macos"
                        ? 1440
                        : 1920
                      : prev.screen_width,
                    screen_height: isDefaultResolution
                      ? nextPlatform === "macos"
                        ? 900
                        : 1080
                      : prev.screen_height,
                  } as ProfileFormValues;
                });
              }}
              options={platformOptions}
              ariaLabel={t("formPlatform")}
              className="w-full"
              disabled={lockedCreatePlatform !== null}
            />
          </div>
          {lockedCreatePlatform !== null && (
            <p
              data-testid="profile-form-platform-locked"
              className="font-ui text-label-sm text-on-surface-muted"
            >
              {t("desktopPlatformLocked")}
            </p>
          )}
        </Row>
        <Row
          label={t("formSeed")}
          hint={
            <>
              <Tooltip content={t("formSeedRangeHint")}>
                <button
                  type="button"
                  data-testid="profile-form-seed-hint"
                  aria-label={t("formSeedRangeHint")}
                  className="tactile-press inline-flex shrink-0 cursor-help items-center rounded-sm text-on-surface-muted hover:text-on-surface focus-visible:outline-2 focus-visible:outline-focus"
                >
                  <AlertCircle
                    aria-hidden="true"
                    className="size-(--component-icon-sm-size) shrink-0"
                  />
                </button>
              </Tooltip>
              <button
                type="button"
                data-testid="profile-form-reseed"
                aria-label={t("formReseed")}
                onClick={() => {
                  setField("fingerprint_seed", randomValidSeed());
                  setReseedSpins((n) => n + 1);
                }}
                className="tactile-press inline-flex shrink-0 cursor-pointer items-center rounded-sm text-on-surface-muted hover:text-on-surface focus-visible:outline-2 focus-visible:outline-focus"
              >
                <motion.span
                  animate={{ rotate: reseedSpins * 180 }}
                  transition={SPRING_CRISP}
                  className="inline-flex shrink-0"
                >
                  <RefreshCw
                    aria-hidden="true"
                    className="size-(--component-icon-sm-size) shrink-0"
                  />
                </motion.span>
              </button>
            </>
          }
        >
          <Input
            type="number"
            min={100000}
            max={999999}
            aria-label={t("formSeed")}
            value={values.fingerprint_seed ?? ""}
            onChange={(event) => {
              const parsed = Number(event.target.value);
              if (Number.isFinite(parsed)) {
                setField("fingerprint_seed", parsed);
              }
            }}
            className="no-spin w-seed font-mono tabular-nums"
          />
          <span data-testid="profile-form-seed" className="sr-only">
            {values.fingerprint_seed ?? ""}
          </span>
        </Row>
        <Row
          label={t("formColorScheme")}
          hint={
            <FieldHelp
              field={t("formColorScheme")}
              text={t("formColorSchemeHelp")}
            />
          }
        >
          <Select
            value={values.color_scheme ?? "light"}
            onValueChange={(value) =>
              setField("color_scheme", normalizeColorScheme(value))
            }
            options={colorSchemeOptions}
            ariaLabel={t("formColorScheme")}
            className="w-full"
          />
        </Row>
        <Row label={t("formResolution")}>
          <div className="flex items-center gap-sm">
            <Input
              type="number"
              aria-label={t("widthPx")}
              value={values.screen_width}
              onChange={(event) =>
                setField("screen_width", Number(event.target.value))
              }
              className="no-spin font-mono tabular-nums"
            />
            <span className="font-mono text-mono-md text-on-surface-muted">
              ×
            </span>
            <Input
              type="number"
              aria-label={t("heightPx")}
              value={values.screen_height}
              onChange={(event) =>
                setField("screen_height", Number(event.target.value))
              }
              className="no-spin font-mono tabular-nums"
            />
          </div>
        </Row>
      </Section>

      <details
        data-testid="profile-form-advanced"
        className="rounded-lg bg-surface p-lg shadow-card"
      >
        <summary className="cursor-pointer select-none font-ui text-headline-md text-on-surface">
          {t("formSectionAdvanced")}
        </summary>
        <div className="mt-md flex flex-col gap-md">
          <div className="grid grid-cols-1 gap-x-lg gap-y-xs @[24rem]:grid-cols-2">
            {ADVANCED_BOOL_FIELDS.map(({ key, labelKey, helpKey }) => (
              <BoolRow
                key={key}
                label={t(labelKey)}
                help={t(helpKey)}
                checked={values[key] as boolean}
                onChange={(checked) =>
                  setField(key, checked as ProfileFormValues[typeof key])
                }
              />
            ))}
          </div>
          <div className="flex flex-col gap-sm border-t border-outline pt-md">
            <div data-testid="profile-form-allow-extensions">
              <BoolRow
                label={t("formAllowExtensions")}
                help={t("formAllowExtensionsHelp")}
                checked={Boolean(values.allow_extensions)}
                onChange={(checked) => setField("allow_extensions", checked)}
              />
            </div>
            <SmoothHeight>
              {values.allow_extensions ? (
                <ProfileExtensionsSelector
                  extensionIds={values.extension_ids ?? []}
                  onChange={(nextIds) => setField("extension_ids", nextIds)}
                />
              ) : null}
            </SmoothHeight>
          </div>
        </div>
      </details>

      <SmoothHeight>
        {showErrors && nameInvalid ? (
          <div
            data-testid="profile-form-error"
            className="font-ui text-label-sm text-danger"
          >
            {t("formValidationError")}
          </div>
        ) : null}
      </SmoothHeight>

      {mode === "create" ? (
        <div className="flex justify-end gap-sm">
          <Button
            data-testid="profile-form-submit"
            variant="secondary"
            disabled={submitDisabled}
            onClick={() => {
              intentRef.current = "create";
              void submitValues();
            }}
          >
            {submitLabel ?? t("formCreate")}
          </Button>
          <Button
            data-testid="profile-form-submit-start"
            variant="primary"
            disabled={submitDisabled}
            onClick={() => {
              intentRef.current = "create-start";
              void submitValues();
            }}
          >
            {t("formCreateAndStart")}
          </Button>
        </div>
      ) : showSaveAndRestart ? (
        <div className="flex justify-end gap-sm">
          <Button
            data-testid="profile-form-submit"
            variant="secondary"
            disabled={submitDisabled}
            onClick={() => {
              intentRef.current = "save";
              void submitValues();
            }}
          >
            {submitLabel ?? t("formSave")}
          </Button>
          <Button
            data-testid="profile-form-submit-restart"
            variant="primary"
            disabled={submitDisabled}
            onClick={() => {
              intentRef.current = "save-restart";
              void submitValues();
            }}
          >
            {submitAndRestartLabel ??
              (isRunning ? t("formSaveAndRestart") : t("formSaveAndStart"))}
          </Button>
        </div>
      ) : (
        <div className="flex justify-end">
          <Button
            data-testid="profile-form-submit"
            variant="primary"
            disabled={submitDisabled}
            onClick={() => {
              intentRef.current = "save";
              void submitValues();
            }}
          >
            {submitLabel ?? t("formSave")}
          </Button>
        </div>
      )}
    </form>
  );
}
