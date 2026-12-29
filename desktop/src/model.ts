import type { Progress } from "./bridge";

export type Mode = "scan" | "github";
export const severity = [
  "critical",
  "high",
  "medium",
  "low",
  "informational",
] as const;
export type Rule = {
  rule_id: string;
  severity: (typeof severity)[number];
  confidence: string;
  title: string;
  category: string;
  explanation: string;
  potential_impact: string;
  recommended_action: string;
};
export type Finding = Rule & {
  id: string;
  path: string;
  line_start: number | null;
  line_end: number | null;
  evidence: string;
  source: string;
  references: string[];
};
export type Dependency = {
  ecosystem: string;
  name: string;
  version: string | null;
  kind: string;
  status: string;
  path: string;
  osv_key?: string;
};
export type Report = {
  profile?: Profile;
  schema_version: string;
  status: "partial" | "complete";
  warning: string;
  findings: Finding[];
  dependencies: Dependency[];
  limits?: {
    max_files: number;
    max_entries: number;
    max_seconds: number;
    max_file_bytes: number;
  };
  coverage: {
    skip_counts?: Record<string, number>;
    exclude_generated?: boolean;
    files_found: number;
    snapshot_files?: number;
    directories_found: number;
    text_files_analyzed: number;
    bytes_read: number;
    skipped_entries: number;
    duration_ms: number;
    stopped_reason: string | null;
  };
  inventory: {
    languages: Record<string, number>;
    files: {
      path: string;
      language: string | null;
      size_bytes: number;
      roles: string[];
    }[];
  };
  skipped: { path: string; reason: string }[];
  osv_preview?: string[];
  osv?: {
    results: Record<string, { ids?: string[]; status: string }>;
    omitted_findings?: number;
  };
  source?: {
    repository: string;
    archive_sha256: string;
    download_bytes?: number;
    download_ms?: number;
  };
};
export const maxFileCount = 500000;
export const maxEntryCount = 1_050_000;
const entryFloors = { standard: 30_000, deep: 150_000, large: maxEntryCount };

// Mirror the native scan request when a custom file count raises the limit.
export function entryLimit({ profile, maxFiles }: Settings) {
  return Math.max(entryFloors[profile], Math.floor(maxFiles * 1.5));
}
export const profiles = {
  standard: {
    maxFiles: 20000,
    fileMB: 1,
    seconds: 60,
    downloadMB: 32,
    downloadSeconds: 60,
  },
  deep: {
    maxFiles: 100000,
    fileMB: 4,
    seconds: 600,
    downloadMB: 256,
    downloadSeconds: 300,
  },
  large: {
    maxFiles: maxFileCount,
    fileMB: 8,
    seconds: 1800,
    downloadMB: 1024,
    downloadSeconds: 900,
  },
};
export type Profile = keyof typeof profiles;
export const profileNames: Record<Profile, string> = {
  standard: "Standard",
  deep: "Deep",
  large: "Large repository",
};
export const fields = [
  ["maxFiles", "File count", maxFileCount],
  ["fileMB", "File size (MiB)", 8],
  ["seconds", "Analysis time (s)", 1800],
  ["downloadMB", "Download (MiB)", 1024],
  ["downloadSeconds", "Download time (s)", 900],
] as const;
export type Settings = {
  profile: Profile;
  excludeGenerated: boolean;
  maxFiles: number;
  seconds: number;
  fileMB: number;
  downloadMB: number;
  downloadSeconds: number;
  history: boolean;
};
export const defaults: Settings = {
  ...profiles.standard,
  profile: "standard",
  excludeGenerated: false,
  history: false,
};
export function selectProfile(settings: Settings, profile: Profile): Settings {
  return { ...settings, ...profiles[profile], profile };
}
export function limitsValid(settings: Settings) {
  return fields.every(
    ([key, , max]) =>
      Number.isInteger(settings[key]) &&
      settings[key] >= 1 &&
      settings[key] <= max,
  );
}
export function restorePreferences(raw: string | null): Settings {
  try {
    const saved = JSON.parse(raw || "null");
    if (!saved || typeof saved.history !== "boolean") return defaults;
    const settings = { ...defaults, ...saved };
    if (
      typeof settings.profile === "string" &&
      Object.hasOwn(profiles, settings.profile) &&
      typeof settings.excludeGenerated === "boolean" &&
      limitsValid(settings)
    )
      return settings;
  } catch {}
  return defaults;
}
export type Target = { mode: Mode; value: string };
export type Summary = Target & {
  date: number;
  findings: number;
  files: number;
  status: string;
  id: string;
};
export const title = (target: Target) =>
  target.mode === "github"
    ? target.value
        .replace(/^https:\/\/github.com\//i, "")
        .replace(/\.git\/?$/, "")
    : target.value.split(/[\\/]/).filter(Boolean).pop() || target.value;
export function valid(target: Target) {
  return target.mode === "github"
    ? /^https:\/\/github\.com\/[a-z0-9][a-z0-9-]{0,38}\/[a-z0-9._-]{1,104}\/?$/i.test(
        target.value,
      )
    : /^[a-z]:[\\/]/i.test(target.value) &&
        !target.value.split(/[\\/]/).includes("..") &&
        !/["\x00-\x1f]/.test(target.value);
}
export function filtered<T extends Rule>(
  items: T[],
  query: string,
  level: string,
) {
  const q = query.trim().toLowerCase();
  return items
    .filter(
      (item) =>
        (!level || item.severity === level) &&
        [
          item.rule_id,
          item.title,
          item.category,
          "path" in item ? String(item.path) : "",
        ]
          .join(" ")
          .toLowerCase()
          .includes(q),
    )
    .sort(
      (a, b) => severity.indexOf(a.severity) - severity.indexOf(b.severity),
    );
}
// Keep displayed report fields aligned with report::invisible in the native exporter.
export const safeText = (value: string) =>
  value.replace(
    /[\x00-\x1f\x7f-\x9f\u061c\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufeff]/g,
    (c) => "\\u" + c.charCodeAt(0).toString(16).padStart(4, "0"),
  );
export const readable = (s: string) => s.replaceAll("_", " ");

export function reviewRows(items: Rule[]) {
  const groups: { item: Rule; matches: Finding[] }[] = [];
  for (const item of items) {
    const finding =
      "path" in item && "evidence" in item ? (item as Finding) : null;
    const group = groups.at(-1);
    const previous = group?.matches.at(-1);
    if (
      finding &&
      group &&
      previous &&
      previous.line_end !== null &&
      finding.line_start === previous.line_end + 1 &&
      finding.rule_id === previous.rule_id &&
      finding.path === previous.path &&
      finding.severity === previous.severity &&
      finding.confidence === previous.confidence &&
      finding.source === previous.source &&
      !finding.references.length &&
      !previous.references.length
    ) {
      group.matches.push(finding);
    } else {
      groups.push({ item, matches: finding ? [finding] : [] });
    }
  }
  return groups;
}

export function pathHint(path: string) {
  if (
    /(^|\/)(vendor|vendors|node_modules|third_party|third-party)\//i.test(path)
  )
    return "This path suggests third-party code. Verify its origin and version.";
  if (
    /(^|\/)(tests?|fixtures?|examples?|samples?|__tests__)(\/|\.)/i.test(path)
  )
    return "This path suggests test or example data. Check whether it is used outside testing.";
  return "";
}

export function dependencySummary(entries: Dependency[]) {
  const counts = new Map<string, number>();
  for (const entry of entries) {
    counts.set(entry.status, (counts.get(entry.status) ?? 0) + 1);
  }
  return [...counts]
    .map(([status, n]) => n.toLocaleString() + " " + readable(status))
    .join(" · ");
}
export function count(n: number, label: string) {
  return n.toLocaleString() + " " + label + (n === 1 ? "" : "s");
}
export function bytes(n: number) {
  if (n < 1024) return n + " B";
  return n < 1048576
    ? (n / 1024).toFixed(1) + " KiB"
    : (n / 1048576).toFixed(1) + " MiB";
}

export function progressDetail(event: Progress) {
  if (event.stage === "indexing")
    return event.files.toLocaleString() + " archive entries checked";
  if (event.stage === "inspecting" && event.total)
    return (
      event.files.toLocaleString() +
      " of " +
      count(event.total, "file") +
      " inventoried"
    );
  if (event.stage === "inspecting" || event.stage === "advisories")
    return count(event.files, "file") + " found";
  if (event.stage !== "downloading" || !event.received) return "";
  const { received, total, elapsed_ms } = event;
  const parts = [bytes(received) + " received"];
  if (total && total >= received)
    parts[0] =
      bytes(received) +
      " of " +
      bytes(total) +
      " · " +
      Math.floor((100 * received) / total) +
      "%";
  if (elapsed_ms && elapsed_ms >= 1000) {
    const speed = (received * 1000) / elapsed_ms;
    parts.push(bytes(Math.round(speed)) + "/s average");
    if (total && total > received)
      parts.push("about " + Math.ceil((total - received) / speed) + "s left");
  }
  return parts.join(" · ");
}
