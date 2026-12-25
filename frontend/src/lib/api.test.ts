import { test } from "node:test";
import assert from "node:assert/strict";
import { api } from "./api";
import { applyIndexEvent, mergeEvents } from "./live";
import { QueryClient } from "@tanstack/react-query";

test("the whole history loads in one request with its filters", async () => {
  const originalFetch = globalThis.fetch;
  const urls: URL[] = [];
  globalThis.fetch = (async (input: RequestInfo | URL) => {
    const url = new URL(String(input), "http://localhost");
    urls.push(url);
    const sessions = Array.from({ length: 2025 }, (_, i) => ({ id: `codex:${i}` }));
    return new Response(JSON.stringify(sessions));
  }) as typeof fetch;
  try {
    const sessions = await api.sessions({
      sources: ["codex"],
      includeSubagents: true,
      includeApprovalReviews: true,
    });
    assert.equal(urls.length, 1);
    assert.deepEqual(urls[0].searchParams.getAll("source"), ["codex"]);
    assert.equal(urls[0].searchParams.get("include_subagents"), "true");
    assert.equal(urls[0].searchParams.get("include_approval_reviews"), "true");
    assert.equal(sessions.length, 2025);
  } finally {
    globalThis.fetch = originalFetch;
  }
});

test("an index event refetches listings and only the chats it names", () => {
  const client = new QueryClient();
  for (const key of [["sessions", {}], ["stats"], ["session", "a"], ["session", "b"]])
    client.setQueryData(key, {});
  const stale = () =>
    client
      .getQueryCache()
      .getAll()
      .filter((q) => q.isStale())
      .map((q) => JSON.stringify(q.queryKey))
      .sort();
  client.setDefaultOptions({ queries: { staleTime: Infinity } });
  applyIndexEvent(client, { version: 2, changed: ["a"], indexing: false });
  assert.deepEqual(stale(), ['["session","a"]', '["sessions",{}]', '["stats"]']);
  applyIndexEvent(client, { version: 3, changed: null, indexing: false });
  assert.ok(stale().includes('["session","b"]'));
});

test("merged events keep every changed id, and a full refetch wins", () => {
  const a = { version: 1, changed: ["a"], indexing: true };
  const b = { version: 2, changed: ["b", "a"], indexing: false };
  assert.deepEqual(mergeEvents(a, b), { version: 2, changed: ["a", "b"], indexing: false });
  assert.equal(mergeEvents(a, { ...b, changed: null }).changed, null);
  assert.equal(mergeEvents({ ...a, changed: null }, b).changed, null);
});
