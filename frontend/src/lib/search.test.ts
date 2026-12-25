import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { markTitle, splitSnippet } from "./search";

describe("splitSnippet", () => {
  it("separates matches from the text around them", () => {
    assert.deepEqual(splitSnippet("run \u0002npm test\u0003 again"), [
      { text: "run ", hit: false },
      { text: "npm test", hit: true },
      { text: " again", hit: false },
    ]);
  });
  it("keeps markup as text", () => {
    assert.deepEqual(splitSnippet("<b>\u0002x\u0003</b>"), [
      { text: "<b>", hit: false },
      { text: "x", hit: true },
      { text: "</b>", hit: false },
    ]);
  });
  it("handles no matches and adjacent markers", () => {
    assert.deepEqual(splitSnippet("plain"), [{ text: "plain", hit: false }]);
    assert.deepEqual(splitSnippet("\u0002a\u0003\u0002b\u0003"), [
      { text: "a", hit: true },
      { text: "b", hit: true },
    ]);
  });
});

describe("markTitle", () => {
  it("marks every match, ignoring case", () => {
    assert.deepEqual(markTitle("Fix Search, then search", "search"), [
      { text: "Fix ", hit: false },
      { text: "Search", hit: true },
      { text: ", then ", hit: false },
      { text: "search", hit: true },
    ]);
  });
});
