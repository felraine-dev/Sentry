import { renderToStaticMarkup } from "react-dom/server";
import { expect, test } from "vitest";
import { Profiles } from "./Profiles";
import {
  defaults,
  entryLimit,
  limitsValid,
  progressDetail,
  restorePreferences,
  selectProfile,
} from "./model";

test("profile choices preserve history and explicit folder exclusions", () => {
  const original = { ...defaults, history: true, excludeGenerated: true };
  const deep = selectProfile(original, "deep");
  const large = selectProfile(deep, "large");
  expect(deep).toMatchObject({
    maxFiles: 100000,
    seconds: 600,
    downloadMB: 256,
    fileMB: 4,
  });
  expect(large).toMatchObject({
    maxFiles: 500000,
    seconds: 1800,
    downloadMB: 1024,
    downloadSeconds: 900,
  });
  expect(limitsValid(large)).toBe(true);
  expect(limitsValid({ ...large, maxFiles: 500001 })).toBe(false);
  expect(limitsValid({ ...large, downloadMB: 1025 })).toBe(false);
  expect(selectProfile(large, "standard")).toEqual(original);
  const html = renderToStaticMarkup(
    <Profiles settings={large} change={() => {}} />,
  );
  expect(html).toContain('aria-label="Large repository" aria-pressed="true"');
  expect(html).toContain("1 GiB");
  expect(html).toContain(
    (1_050_000).toLocaleString() + " files and folders combined",
  );
  expect(html).toContain("folders are excluded");
});

test("custom file counts can raise the combined limit within profile bounds", () => {
  expect(entryLimit(defaults)).toBe(30_000);
  expect(entryLimit({ ...defaults, maxFiles: 500_000 })).toBe(750_000);
  expect(entryLimit({ ...defaults, profile: "deep", maxFiles: 1 })).toBe(
    150_000,
  );
  expect(entryLimit({ ...defaults, profile: "large", maxFiles: 1 })).toBe(
    1_050_000,
  );
});

test("old preferences retain manual limits and never silently enable exclusions", () => {
  const restored = restorePreferences(
    JSON.stringify({ maxFiles: 35000, seconds: 300, history: true }),
  );
  expect(restored).toEqual({
    ...defaults,
    maxFiles: 35000,
    seconds: 300,
    history: true,
  });
  expect(restored.excludeGenerated).toBe(false);
  expect(restorePreferences('{"profile":"__proto__","history":true}')).toEqual(
    defaults,
  );
  expect(restorePreferences("{")).toEqual(defaults);
});

test("index validation and file progress are distinct", () => {
  expect(progressDetail({ stage: "indexing", files: 500 })).toBe(
    "500 archive entries checked",
  );
  expect(progressDetail({ stage: "inspecting", files: 23, total: 80 })).toBe(
    "23 of 80 files inventoried",
  );
});
