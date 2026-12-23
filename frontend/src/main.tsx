import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { RouterProvider } from "@tanstack/react-router";
import { router } from "./router";
import { migrateOldTabs } from "./lib/tabs";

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
    },
  },
});

migrateOldTabs();

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <RouterProvider router={router} />
    </QueryClientProvider>
  </StrictMode>,
);
