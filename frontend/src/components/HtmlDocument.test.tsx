import { test } from "node:test";
import assert from "node:assert/strict";
import { renderToStaticMarkup } from "react-dom/server";
import { findHtml, HtmlDocument, lockedDocument } from "./HtmlDocument";

const doc = "<!doctype html><html><head><title>t</title></head><body><script>alert(1)</script></body></html>";

test("HTML documents render as inert source, not markup", () => {
  const html = renderToStaticMarkup(<HtmlDocument html={doc} />);
  assert.ok(!html.includes("<script>"));
  assert.ok(html.includes("&lt;script&gt;"));
  assert.ok(!html.includes("<iframe"));
});

test("previews get a lockdown policy before any content", () => {
  const locked = lockedDocument(doc);
  assert.ok(locked.indexOf("Content-Security-Policy") < locked.indexOf("<title>"));
  assert.ok(locked.includes("default-src 'none'"));
  assert.ok(lockedDocument("<p>hi</p>").startsWith("<meta"));
});

test("documents are found in html_preview input and in tool output", () => {
  assert.equal(findHtml({ html: "<p>x</p>" }, ""), "<p>x</p>");
  assert.equal(findHtml({}, doc), doc);
  assert.equal(findHtml({ path: "a.txt" }, "plain"), null);
});
