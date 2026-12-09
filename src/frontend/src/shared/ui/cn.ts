import { clsx, type ClassValue } from "clsx";
import { extendTailwindMerge } from "tailwind-merge";

const customTwMerge = extendTailwindMerge({
  extend: {
    classGroups: {
      "font-size": [
        {
          text: [
            "headline-lg",
            "headline-md",
            "title-sm",
            "body-md",
            "body-sm",
            "label-md",
            "label-sm",
            "mono-md",
            "mono-caps",
          ],
        },
      ],
      shadow: [{ shadow: ["card", "pill", "lg", "xl"] }],
    },
  },
});

export function cn(...inputs: ClassValue[]): string {
  return customTwMerge(clsx(inputs));
}
