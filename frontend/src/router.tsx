/**
 * Every view has a URL. `/chat/<encodeURIComponent(id)>` is a committed link:
 * other apps (Delta) open chats with it, so view options only ever go in
 * search params, never in the path.
 */

import {
  createRootRoute,
  createRoute,
  createRouter,
} from "@tanstack/react-router";
import { Shell } from "./App";
import { HomePage } from "./pages/HomePage";
import { ChatPage } from "./pages/ChatPage";
import type { ChatSearch } from "./lib/navigation";

const rootRoute = createRootRoute({ component: Shell });

const homeRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/",
  component: HomePage,
});

export const chatRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/chat/$chatId",
  validateSearch: (search: Record<string, unknown>): ChatSearch => ({
    split: typeof search.split === "string" ? search.split : undefined,
    turn:
      search.turn != null && Number.isInteger(Number(search.turn)) && Number(search.turn) >= 0
        ? Number(search.turn)
        : undefined,
  }),
  component: ChatPage,
});

export const router = createRouter({
  routeTree: rootRoute.addChildren([homeRoute, chatRoute]),
  defaultPreload: "intent",
});

declare module "@tanstack/react-router" {
  interface Register {
    router: typeof router;
  }
}
