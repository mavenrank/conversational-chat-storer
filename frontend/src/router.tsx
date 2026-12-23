/**
 * Every view has a URL. `/chat/<encodeURIComponent(id)>` is a committed link:
 * other apps (Delta) open chats with it, so view options only ever go in
 * search params, never in the path.
 */

import {
  createRootRoute,
  createRoute,
  createRouter,
  redirect,
} from "@tanstack/react-router";
import { Shell } from "./App";
import { ChatsHome } from "./pages/ChatsHome";
import { ChatPage } from "./pages/ChatPage";
import { StatsPage, validateStatsSearch } from "./pages/StatsPage";
import { ProjectPage, ProjectsPage } from "./pages/ProjectsPage";
import { MachinePage, MachinesPage } from "./pages/MachinesPage";
import { AgentRunPage, AgentsPage } from "./pages/AgentsPage";
import { SearchPage, validateSearchPage } from "./pages/SearchPage";
import { SettingsPage } from "./pages/SettingsPage";
import type { ChatSearch } from "./lib/navigation";

const rootRoute = createRootRoute({ component: Shell });

const homeRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/",
  component: ChatsHome,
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

const statsRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/stats",
  validateSearch: validateStatsSearch,
  component: StatsPage,
});

const projectsRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/projects",
  component: ProjectsPage,
});

const projectRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/projects/$projectId",
  component: ProjectPage,
});

const machinesRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/machines",
  component: MachinesPage,
});

const machineRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/machines/$name",
  component: MachinePage,
});

const agentsRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/agents",
  component: AgentsPage,
});

const agentRunRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/agents/$chatId",
  component: AgentRunPage,
});

const searchRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/search",
  validateSearch: validateSearchPage,
  component: SearchPage,
});

// Spending moved into Statistics; old links still work.
const spendRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/spend",
  beforeLoad: () => {
    throw redirect({ to: "/stats", search: { view: "spending" } });
  },
});

const settingsIndexRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/settings",
  beforeLoad: () => {
    throw redirect({ to: "/settings/$section", params: { section: "general" } });
  },
});

const settingsRoute = createRoute({
  getParentRoute: () => rootRoute,
  path: "/settings/$section",
  component: SettingsPage,
});

export const router = createRouter({
  routeTree: rootRoute.addChildren([homeRoute, chatRoute, statsRoute, projectsRoute, projectRoute, machinesRoute, machineRoute, agentsRoute, agentRunRoute, searchRoute, spendRoute, settingsIndexRoute, settingsRoute]),
  defaultPreload: "intent",
});

declare module "@tanstack/react-router" {
  interface Register {
    router: typeof router;
  }
}
