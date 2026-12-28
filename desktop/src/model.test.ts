import { test, expect } from "vitest";
import { filtered, valid, safeText, defaults, type Rule } from "./model";

test("local and remote target types cannot cross", () => {
  expect(valid({ mode: "scan", value: "F:\\Projects\\Repo" })).toBe(true);
  for (const value of [
    "https://github.com/a/b",
    "C:\\a\\..\\b",
    "\\\\host\\share",
    "-t",
  ])
    expect(valid({ mode: "scan", value })).toBe(false);
  expect(valid({ mode: "github", value: "https://github.com/a/b" })).toBe(true);
  for (const value of [
    "http://github.com/a/b",
    "https://github.com/a/b?token",
    "https://github.com.evil/a/b",
  ])
    expect(valid({ mode: "github", value })).toBe(false);
});
test("history is disabled by default", () =>
  expect(defaults.history).toBe(false));
test("sort and filter preserve the source array", () => {
  const rows = [
    { rule_id: "AI001", severity: "low" },
    { rule_id: "AI002", severity: "high" },
  ] as Rule[];
  expect(filtered(rows, "ai", "")[0].rule_id).toBe("AI002");
  expect(filtered(rows, "ai", "low")).toEqual([rows[0]]);
  expect(rows[0].rule_id).toBe("AI001");
});
test("display direction markers as text", () =>
  expect(safeText("a\u202eb")).toBe("a\\u202eb"));
