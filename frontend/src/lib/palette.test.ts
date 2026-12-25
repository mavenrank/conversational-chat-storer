import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { rankTitles } from "./palette";

const chat = (title: string, updated_at: string) => ({ title, updated_at });

describe("rankTitles", () => {
  const items = [
    chat("Old search fix", "2026-01-01"),
    chat("Research notes", "2026-12-01"),
    chat("Search page", "2026-06-01"),
    chat("Fix the search box", "2026-11-01"),
    chat("Unrelated", "2026-12-20"),
  ];
  it("prefers a title start, then a word start, then anywhere", () => {
    assert.deepEqual(
      rankTitles(items, "search").map((c) => c.title),
      ["Search page", "Fix the search box", "Old search fix", "Research notes"],
    );
  });
  it("needs every word, in any order", () => {
    assert.deepEqual(rankTitles(items, "fix search").map((c) => c.title), [
      "Fix the search box",
      "Old search fix",
    ]);
  });
  it("returns nothing for an empty query", () => {
    assert.deepEqual(rankTitles(items, "  "), []);
  });
});
