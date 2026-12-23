/** Installing CCS as an app (PWA), where the browser offers it. */

import { useSyncExternalStore } from "react";

type InstallEvent = Event & { prompt: () => Promise<void>; userChoice: Promise<unknown> };

let deferred: InstallEvent | null = null;
const listeners = new Set<() => void>();
const notify = () => listeners.forEach((l) => l());

if (typeof window !== "undefined") {
  // The browser fires this once, early; keep it for the Install button.
  window.addEventListener("beforeinstallprompt", (event) => {
    event.preventDefault();
    deferred = event as InstallEvent;
    notify();
  });
  window.addEventListener("appinstalled", () => {
    deferred = null;
    notify();
  });
}

const standalone = () =>
  typeof window !== "undefined" && window.matchMedia("(display-mode: standalone)").matches;

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function useInstallPrompt() {
  const available = useSyncExternalStore(subscribe, () => deferred !== null);
  return {
    available,
    installed: standalone(),
    prompt: async () => {
      const event = deferred;
      if (!event) return;
      await event.prompt();
      await event.userChoice;
      deferred = null;
      notify();
    },
  };
}
