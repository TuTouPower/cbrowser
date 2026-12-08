/**
 * t0353: build the copyable macOS shell command that runs the host exporter.
 *
 * The one-time import token is written through a quoted heredoc into a 0600
 * file instead of being passed on the command line, so it never appears in
 * shell history or the process argument vector.
 */

export const IMPORT_TOKEN_FILE = "$HOME/.config/cbrowser/import_token";

export interface ChromeImportCommandOptions {
  token: string;
  chromeProfile: string;
  targetMode: "new" | "existing";
  newName?: string;
  profileId?: string;
  includeHistory: boolean;
  includePasswords: boolean;
  rebind: boolean;
  importPort: number | null;
}

export function shellQuote(value: string): string {
  return `'${value.replaceAll("'", "'\\''")}'`;
}

export function buildChromeImportCommand(
  options: ChromeImportCommandOptions,
): string {
  const lines = [
    "umask 077 && mkdir -p \"$HOME/.config/cbrowser\"",
    `cat > "${IMPORT_TOKEN_FILE}" <<'CBROWSER_CIMP'`,
    options.token,
    "CBROWSER_CIMP",
    `chmod 600 "${IMPORT_TOKEN_FILE}"`,
    "cbrowser-agent chrome-import export \\",
    `  --profile ${shellQuote(options.chromeProfile)} \\`,
  ];
  if (options.targetMode === "existing") {
    lines.push("  --target existing \\");
    lines.push(`  --profile-id ${shellQuote(options.profileId ?? "")} \\`);
  } else {
    lines.push("  --target new \\");
    lines.push(`  --name ${shellQuote(options.newName ?? "Chrome-Import")} \\`);
    lines.push("  --direct-egress-confirmed \\");
  }
  lines.push("  --confirm-keychain \\");
  if (options.includeHistory) lines.push("  --include-history \\");
  if (options.includePasswords) {
    lines.push("  --include-passwords \\");
    lines.push("  --confirm-passwords \\");
  }
  if (options.targetMode === "existing" && options.rebind) {
    lines.push("  --binding-policy rebind \\");
  }
  lines.push(`  --import-token-file "${IMPORT_TOKEN_FILE}" \\`);
  if (options.importPort !== null) {
    lines.push(
      `  --import-url ${shellQuote(
        `http://127.0.0.1:${options.importPort}/api/v1/import-jobs`,
      )} \\`,
    );
  }
  const last = lines.at(-1) ?? "";
  lines[lines.length - 1] = last.replace(/ \\$/, "");
  return lines.join("\n");
}
