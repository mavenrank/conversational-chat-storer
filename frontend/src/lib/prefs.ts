/** Display preferences, kept across reloads. */

import { create } from "zustand";
import { persist } from "zustand/middleware";

interface Prefs {
  theme: "dark" | "light";
  includeSubagents: boolean;
  showApprovalReviews: boolean;
  set: (next: Partial<Omit<Prefs, "set">>) => void;
}

// Earlier versions kept each preference under its own key.
const legacy = (key: string) => localStorage.getItem(key);

export const usePrefs = create<Prefs>()(
  persist(
    (set) => ({
      theme: (legacy("ccsweb.theme") as "dark" | "light" | null) ?? "dark",
      includeSubagents: legacy("ccsweb.includeAgentRuns") === "true",
      showApprovalReviews: legacy("ccsweb.showApprovalReviews") === "true",
      set: (next) => set(next),
    }),
    {
      name: "ccsweb.prefs.v1",
      partialize: ({ theme, includeSubagents, showApprovalReviews }) => ({
        theme,
        includeSubagents,
        showApprovalReviews,
      }),
    },
  ),
);
