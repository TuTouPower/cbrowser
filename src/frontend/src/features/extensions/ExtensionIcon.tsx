import { useState } from "react";
import { Puzzle } from "lucide-react";

export function ExtensionIcon({
  hasIcon,
  iconUrl,
  size = "md",
}: {
  hasIcon?: boolean;
  iconUrl?: string | null;
  size?: "md" | "lg";
}) {
  const [failedUrl, setFailedUrl] = useState<string | null>(null);
  const sizeClass =
    size === "lg"
      ? "size-(--component-icon-lg-size)"
      : "size-(--component-icon-md-size)";

  if (hasIcon && iconUrl && failedUrl !== iconUrl) {
    return (
      <img
        src={iconUrl}
        alt=""
        onError={() => setFailedUrl(iconUrl)}
        className={`${sizeClass} shrink-0 rounded-sm object-contain`}
      />
    );
  }

  return (
    <Puzzle
      aria-hidden="true"
      className={`${sizeClass} shrink-0 text-on-surface-muted`}
    />
  );
}
