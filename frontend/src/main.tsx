import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { QueryClient } from "@tanstack/react-query";
import { PersistQueryClientProvider } from "@tanstack/react-query-persist-client";
import { CACHE_BUSTER, MAX_AGE_MS, persister, shouldPersist } from "./lib/persist";
import { RouterProvider } from "@tanstack/react-router";
import { router } from "./router";
import { migrateOldTabs } from "./lib/recent";

/*
 * Self-hosted Geist. Fontsource ships the woff2 files inside the package, so
 * Vite fingerprints and emits them into the bundle — the app renders correctly
 * with no network at all. Only the weights actually used are imported; each one
 * is a separate file, so importing the full 100-900 range would ship ~9x the
 * bytes for nothing.
 */
import "@fontsource/geist-sans/400.css";
import "@fontsource/geist-sans/500.css";
import "@fontsource/geist-sans/600.css";
import "@fontsource/geist-sans/700.css";

import "./index.css";

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      // The server pushes every change (see lib/live.ts), so data stays fresh
      // until an event says otherwise; nothing polls or refetches on focus.
      staleTime: Infinity,
      refetchOnWindowFocus: false,
      retry: 1,
      // Unused chats leave memory after half an hour; listings and open chats
      // are always in use, so they stay and are saved (see lib/persist.ts).
      gcTime: 30 * 60 * 1000,
      // Show what is cached even when the server is unreachable.
      networkMode: "offlineFirst",
    },
  },
});

migrateOldTabs();

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <PersistQueryClientProvider
      client={queryClient}
      persistOptions={{
        persister,
        maxAge: MAX_AGE_MS,
        buster: CACHE_BUSTER,
        dehydrateOptions: { shouldDehydrateQuery: shouldPersist },
      }}
    >
      <RouterProvider router={router} />
    </PersistQueryClientProvider>
  </StrictMode>,
);
