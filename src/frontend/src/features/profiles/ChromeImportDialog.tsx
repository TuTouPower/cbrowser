import { useEffect, useState } from "react";
import { Check, Copy, Download } from "lucide-react";
import { useI18n } from "../../i18n";
import { useApiClient } from "../../shared/api/client_context";
import type { ApiClient } from "../../shared/api/client";
import { canWriteClipboard } from "../../shared/clipboard";
import {
  Banner,
  Button,
  Checkbox,
  Dialog,
  FieldLabel,
  Input,
  Select,
  type SelectOption,
} from "../../shared/ui";
import {
  useIssueImportTokenMutation,
  useProfilesCollectionQuery,
} from "./useProfilesQuery";
import {
  buildChromeImportCommand,
  IMPORT_TOKEN_FILE,
} from "./chrome_import_command";

export interface ChromeImportDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  importPort: number | null;
  defaultTargetProfileId?: string;
  client?: ApiClient;
}

export function ChromeImportDialog(props: ChromeImportDialogProps) {
  if (!props.open) return null;
  return <ChromeImportDialogBody {...props} />;
}

function ChromeImportDialogBody({
  onOpenChange,
  importPort,
  defaultTargetProfileId,
  client,
}: ChromeImportDialogProps) {
  const { t } = useI18n();
  const contextClient = useApiClient();
  const api = client ?? contextClient;
  const issueToken = useIssueImportTokenMutation(api);
  const stoppedProfiles = useProfilesCollectionQuery(
    { status: "stopped", page_size: 100 },
    api,
  );

  const [targetMode, setTargetMode] = useState<"new" | "existing">(
    defaultTargetProfileId ? "existing" : "new",
  );
  const [chromeProfile, setChromeProfile] = useState("Default");
  const [newName, setNewName] = useState("Chrome-Import");
  const [profileId, setProfileId] = useState(defaultTargetProfileId ?? "");
  const [includeHistory, setIncludeHistory] = useState(false);
  const [includePasswords, setIncludePasswords] = useState(false);
  const [directEgressConfirmed, setDirectEgressConfirmed] = useState(false);
  const [rebind, setRebind] = useState(false);
  const [command, setCommand] = useState<string | null>(null);
  const [expiresAt, setExpiresAt] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const copySupported = canWriteClipboard();

  const profileOptions: SelectOption[] =
    stoppedProfiles.data?.items?.map((item) => ({
      value: item.id,
      label: item.name,
    })) ?? [];

  const modeOptions: SelectOption[] = [
    { value: "new", label: t("importTargetNew") },
    { value: "existing", label: t("importTargetExisting") },
  ];

  const canGenerate =
    chromeProfile.trim().length > 0 &&
    (targetMode === "new"
      ? newName.trim().length > 0 && directEgressConfirmed
      : profileId.length > 0);

  useEffect(() => {
    setCopied(false);
  }, [command]);

  const generate = async () => {
    if (!canGenerate) return;
    setError(null);
    setCopied(false);
    try {
      const issued = await issueToken.mutateAsync({});
      setExpiresAt(issued.expires_at);
      setCommand(
        buildChromeImportCommand({
          token: issued.token,
          chromeProfile: chromeProfile.trim(),
          targetMode,
          newName: newName.trim(),
          profileId,
          includeHistory,
          includePasswords,
          rebind,
          importPort,
        }),
      );
    } catch (err) {
      setCommand(null);
      setExpiresAt(null);
      setError(
        t("importIssueFailed", {
          error: err instanceof Error ? err.message : String(err),
        }),
      );
    }
  };

  const copy = async () => {
    if (!command || !canWriteClipboard()) return;
    try {
      await navigator.clipboard.writeText(command);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
    }
  };

  return (
    <Dialog
      trigger={<span />}
      title={t("importDialogTitle")}
      size="xl"
      open
      onOpenChange={onOpenChange}
      closeLabel={t("cancel")}
    >
      <div data-testid="chrome-import-dialog" className="flex flex-col gap-md">
        <Banner tone="warning" testId="chrome-import-risk">
          <div className="flex flex-col gap-xs">
            <span>{t("importRiskEgress")}</span>
            <span>{t("importRiskFingerprint")}</span>
            {includePasswords ? <span>{t("importRiskPasswords")}</span> : null}
          </div>
        </Banner>

        <div className="grid grid-cols-1 gap-md sm:grid-cols-2">
          <div className="flex flex-col gap-xs">
            <FieldLabel htmlFor="chrome-import-mode">
              {t("importTargetMode")}
            </FieldLabel>
            <Select
              ariaLabel={t("importTargetMode")}
              value={targetMode}
              onValueChange={(value) => {
                const next = value === "existing" ? "existing" : "new";
                setTargetMode(next);
                if (next === "new") setRebind(false);
                setCommand(null);
                setCopied(false);
              }}
              options={modeOptions}
            />
          </div>
          <div className="flex flex-col gap-xs">
            <FieldLabel htmlFor="chrome-import-profile">
              {t("importChromeProfile")}
            </FieldLabel>
            <Input
              id="chrome-import-profile"
              label={t("importChromeProfile")}
              placeholder={t("importChromeProfilePlaceholder")}
              value={chromeProfile}
              onChange={(event) => {
                setChromeProfile(event.target.value);
                setCommand(null);
              }}
            />
          </div>
          {targetMode === "new" ? (
            <div className="flex flex-col gap-xs">
              <FieldLabel htmlFor="chrome-import-name">
                {t("importNewName")}
              </FieldLabel>
              <Input
                id="chrome-import-name"
                label={t("importNewName")}
                placeholder={t("importNewNamePlaceholder")}
                value={newName}
                onChange={(event) => {
                  setNewName(event.target.value);
                  setCommand(null);
                }}
              />
            </div>
          ) : (
            <div className="flex flex-col gap-xs">
              <FieldLabel htmlFor="chrome-import-target">
                {t("importTargetProfile")}
              </FieldLabel>
              <Select
                ariaLabel={t("importTargetProfile")}
                value={profileId}
                onValueChange={(value) => {
                  setProfileId(value);
                  setCommand(null);
                  setCopied(false);
                }}
                options={profileOptions}
                placeholder={
                  stoppedProfiles.isLoading
                    ? t("loading")
                    : t("importNoStoppedProfiles")
                }
                disabled={profileOptions.length === 0}
              />
            </div>
          )}
        </div>

        <div className="flex flex-col gap-sm">
          {targetMode === "new" ? (
            <label className="flex items-center gap-sm font-ui text-body-sm text-on-surface">
              <Checkbox
                checked={directEgressConfirmed}
                onCheckedChange={(value) => {
                  setDirectEgressConfirmed(value);
                  setCommand(null);
                }}
                label={t("importDirectEgress")}
              />
              <span>{t("importDirectEgress")}</span>
            </label>
          ) : null}
          <label className="flex items-center gap-sm font-ui text-body-sm text-on-surface">
            <Checkbox
              checked={includeHistory}
              onCheckedChange={(value) => {
                setIncludeHistory(value);
                setCommand(null);
              }}
              label={t("importIncludeHistory")}
            />
            <span>{t("importIncludeHistory")}</span>
          </label>
          <label className="flex items-center gap-sm font-ui text-body-sm text-on-surface">
            <Checkbox
              checked={includePasswords}
              onCheckedChange={(value) => {
                setIncludePasswords(value);
                setCommand(null);
              }}
              label={t("importIncludePasswords")}
            />
            <span>{t("importIncludePasswords")}</span>
          </label>
          {targetMode === "existing" ? (
            <label className="flex items-center gap-sm font-ui text-body-sm text-on-surface">
              <Checkbox
                checked={rebind}
                onCheckedChange={(value) => {
                  setRebind(value);
                  setCommand(null);
                }}
                label={t("importRebind")}
              />
              <span>{t("importRebind")}</span>
            </label>
          ) : null}
        </div>

        <div className="flex items-center gap-sm">
          <Button
            data-testid="chrome-import-generate"
            variant="primary"
            disabled={!canGenerate || issueToken.isPending}
            onClick={() => void generate()}
          >
            <Download
              aria-hidden="true"
              className="size-(--component-icon-md-size)"
            />
            <span>
              {command ? t("importRegenerate") : t("importGenerate")}
            </span>
          </Button>
          {expiresAt ? (
            <span className="font-mono text-mono-md text-on-surface-muted">
              {t("importTokenExpiry", { time: expiresAt })}
            </span>
          ) : null}
        </div>

        {error ? (
          <Banner tone="danger" testId="chrome-import-error">
            {error}
          </Banner>
        ) : null}

        {command ? (
          <div className="flex flex-col gap-sm">
            <div className="flex items-center justify-between gap-sm">
              <h3 className="font-ui text-label-md text-on-surface">
                {t("importCommandTitle")}
              </h3>
              {copySupported ? (
                <Button
                  data-testid="chrome-import-copy"
                  size="sm"
                  variant="secondary"
                  onClick={() => void copy()}
                >
                  {copied ? (
                    <Check
                      aria-hidden="true"
                      className="size-(--component-icon-sm-size)"
                    />
                  ) : (
                    <Copy
                      aria-hidden="true"
                      className="size-(--component-icon-sm-size)"
                    />
                  )}
                  <span>{copied ? t("importCopied") : t("importCopyCommand")}</span>
                </Button>
              ) : null}
            </div>
            <pre
              data-testid="chrome-import-command"
              className="overflow-x-auto rounded-md border border-outline bg-surface-subtle p-md font-mono text-mono-md text-on-surface"
            >
              <code>{command}</code>
            </pre>
            <p className="font-ui text-body-sm text-on-surface-muted">
              {t("importCommandHint", { path: IMPORT_TOKEN_FILE })}
            </p>
            {!copySupported ? (
              <p
                data-testid="chrome-import-copy-unavailable"
                className="font-ui text-body-sm text-warning"
              >
                {t("importCopyUnavailable")}
              </p>
            ) : null}
          </div>
        ) : null}
      </div>
    </Dialog>
  );
}
