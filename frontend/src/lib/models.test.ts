import { describe, test } from "node:test";
import assert from "node:assert/strict";
import { modelLabel, modelSource } from "./models";

describe("model names", () => {
  test("Claude ids read as family and version, without dates", () => {
    assert.equal(modelLabel("claude-opus-5-5"), "Opus 5.5");
    assert.equal(modelLabel("claude-sonnet-4-5-20250929"), "Sonnet 4.5");
    assert.equal(modelLabel("claude-opus-5"), "Opus 5");
  });
  test("GPT and Gemini ids", () => {
    assert.equal(modelLabel("gpt-5.5-codex"), "GPT-5.5 Codex");
    assert.equal(modelLabel("gpt-6.1-sol"), "GPT-6.1 Sol");
    assert.equal(modelLabel("gemini-2.5-pro"), "Gemini 2.5 Pro");
    assert.equal(modelLabel("kimi-k2"), "kimi-k2");
  });
  test("logos follow the lab", () => {
    assert.equal(modelSource("claude-haiku-5-5"), "claude");
    assert.equal(modelSource("gpt-5.5"), "codex");
    assert.equal(modelSource("deepseek-v4"), null);
  });
});
