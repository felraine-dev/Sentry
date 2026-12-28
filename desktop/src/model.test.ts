import { test, expect } from "vitest";
import {
  dependencySummary,
  filtered,
  valid,
  safeText,
  defaults,
  progressDetail,
  type Rule,
} from "./model";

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
test("dependency summary distinguishes unchecked entries, missing versions and lookup errors", () => {
  const entries = ["unchecked", "unresolved", "unchecked", "lookup_failed"].map(
    (status) => ({
      status,
      name: "demo",
      ecosystem: "npm",
      kind: "declared",
      path: "package.json",
      version: null,
    }),
  );
  expect(dependencySummary(entries)).toBe(
    "2 unchecked · 1 unresolved · 1 lookup failed",
  );
});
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

test("snapshot progress never invents totals or lists files before inspection", () => {
  for (const stage of ["starting", "contacting", "waiting", "validating"])
    expect(progressDetail({ stage, files: 0 })).toBe("");
  const transfer = { stage: "downloading", files: 0, received: 1048576 };
  expect(progressDetail(transfer)).toBe("1.0 MiB received");
  expect(progressDetail({ ...transfer, elapsed_ms: 2000, total: null })).toBe(
    "1.0 MiB received · 512.0 KiB/s average",
  );
  expect(
    progressDetail({ ...transfer, elapsed_ms: 2000, total: 4194304 }),
  ).toBe("1.0 MiB of 4.0 MiB · 25% · 512.0 KiB/s average · about 6s left");
  expect(progressDetail({ stage: "inspecting", files: 25 })).toBe(
    "25 files found",
  );
});
