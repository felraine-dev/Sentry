import {
  bytes,
  count,
  maxEntryCount,
  maxFileCount,
  readable,
  type Report,
} from "./model";

function stopAdvice({ coverage: c, limits }: Report) {
  const smaller = "Inspect smaller local folders separately.";
  const total = c.snapshot_files;
  switch (c.stopped_reason) {
    case "file_limit": {
      const reached = limits?.max_files ?? c.files_found;
      const observed =
        total === undefined
          ? count(c.files_found, "file") +
            " inventoried. The remaining count is unknown."
          : c.files_found.toLocaleString() +
            " of " +
            count(total, "file") +
            " inventoried.";
      const action =
        reached >= maxFileCount || (total && total > maxFileCount)
          ? smaller
          : "Increase File count" +
            (total ? " to at least " + total.toLocaleString() : "") +
            " and rescan.";
      return (
        "Reached the file limit of " +
        reached.toLocaleString() +
        ". " +
        observed +
        " " +
        action
      );
    }
    case "entry_limit":
      return (
        "Reached the combined file and folder limit" +
        (limits ? " of " + limits.max_entries.toLocaleString() : "") +
        ". " +
        (limits && limits.max_entries < maxEntryCount
          ? "Choose a larger scan profile or inspect smaller folders."
          : smaller)
      );
    case "time_limit":
      return (
        "Analysis reached its time limit" +
        (limits ? " of " + limits.max_seconds + "s" : "") +
        ". " +
        (limits && limits.max_seconds >= 1800
          ? smaller
          : "Increase Analysis time and rescan.")
      );
    default:
      return c.stopped_reason
        ? "Inspection stopped early at the " +
            readable(c.stopped_reason) +
            ". " +
            smaller
        : "";
  }
}

export function Coverage({
  report,
  onAdjust,
}: {
  report: Report;
  onAdjust?: () => void;
}) {
  const { limits, coverage, skipped, osv } = report;
  const stop = stopAdvice(report);
  let binaries = 0,
    oversized = 0,
    longLines = 0,
    syntax = 0,
    other = 0;
  const reasons =
    coverage.skip_counts ??
    skipped.reduce<Record<string, number>>((counts, { reason }) => {
      counts[reason] = (counts[reason] ?? 0) + 1;
      return counts;
    }, {});
  for (const [reason, n] of Object.entries(reasons)) {
    if (reason === "binary") binaries += n;
    else if (reason === "file_size_limit") oversized += n;
    else if (reason === "line_limit") longLines += n;
    else if (reason.startsWith("syntax_") || reason.startsWith("parser_"))
      syntax += n;
    else if (
      reason !== coverage.stopped_reason &&
      reason !== "excluded_directory"
    )
      other += n;
  }
  const notes = [
    reasons.excluded_directory &&
      count(reasons.excluded_directory, "folder") + " excluded by choice",
    binaries && count(binaries, "binary file") + " excluded from text analysis",
    oversized &&
      count(oversized, "file") +
        " over " +
        (limits ? bytes(limits.max_file_bytes) : "the file size limit"),
    longLines &&
      count(longLines, "file") + " exceeded a line or script length limit",
    syntax && count(syntax, "file") + " with incomplete syntax checks",
    other && count(other, "other skip"),
  ].filter(Boolean);
  const failed = Object.values(osv?.results ?? {}).filter(
    (r) => r.status === "lookup_failed",
  ).length;
  const adjustable =
    !!oversized ||
    ["file_limit", "entry_limit", "time_limit"].includes(
      coverage.stopped_reason ?? "",
    );
  if (!stop && !notes.length && !failed && !osv?.omitted_findings) return null;
  return (
    <section className="coverage" aria-label="Coverage details">
      {stop && <strong>{stop}</strong>}
      {!!notes.length && <p>{notes.join(" · ")}. See Skipped for details.</p>}
      {!!failed && (
        <p>
          {count(failed, "OSV lookup")} failed. Check Dependencies for affected
          versions.
        </p>
      )}
      {!!osv?.omitted_findings && (
        <p>
          {count(osv.omitted_findings, "advisory finding")} omitted at the
          findings limit. See Dependencies.
        </p>
      )}
      {adjustable && onAdjust && (
        <button className="link" onClick={onAdjust}>
          Adjust scan limits
        </button>
      )}
    </section>
  );
}
