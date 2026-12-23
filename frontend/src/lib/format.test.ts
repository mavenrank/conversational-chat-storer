import { describe, test } from "node:test";
import assert from "node:assert/strict";
import { formatRelative, formatWhen, parseTimestamp } from "./format";

describe("chat timestamps", () => {
  test("legacy UTC, explicit UTC and offsets describe the same instant", () => {
    const instant = Date.UTC(2026, 9, 1, 11, 30);
    for (const value of ["2026-10-01T11:30:00", "2026-10-01T11:30:00Z", "2026-10-01T17:00:00+05:30"]) {
      assert.equal(parseTimestamp(value).getTime(), instant);
    }
  });
  test("invalid and future dates do not masquerade as active chats", () => {
    assert.equal(formatRelative("invalid"), "");
    assert.notEqual(formatRelative(new Date(Date.now() + 86_400_000).toISOString()), "just now");
  });
});

describe("formatWhen", () => {
  const now = new Date(2026, 11, 23, 21, 0);
  test("today shows only hours and minutes", () => {
    const text = formatWhen(new Date(2026, 11, 23, 19, 14, 30).toISOString(), now);
    assert.match(text, /7:14/);
    assert.doesNotMatch(text, /30|Dec|2026/);
  });
  test("earlier this year adds the day, another year adds the year", () => {
    assert.match(formatWhen(new Date(2026, 10, 2, 8, 5).toISOString(), now), /Nov.*8:05/);
    assert.match(formatWhen(new Date(2025, 10, 2, 8, 5).toISOString(), now), /2025.*8:05/);
  });
});
