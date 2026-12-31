import { renderToStaticMarkup } from "react-dom/server";
import { expect, test } from "vitest";
import { Results, Rows } from "./Results";
import type { Report, Finding } from "./model";

test("large file lists start with a bounded, labelled table and escape filenames", () => {
  const html = renderToStaticMarkup(
    <Rows
      headers={["Path", "Size"]}
      rows={Array.from({ length: 10000 }, (_, n) => [
        "<sample" + n + ">",
        "1 KB",
      ])}
    />,
  );
  expect(html).toContain('<th scope="col">Path</th>');
  expect(html).toContain("&lt;sample99&gt;");
  expect(html).not.toContain("&lt;sample100&gt;");
  expect(html).toContain("Show more");
});

const finding: Finding = {
  id: "F1",
  severity: "medium",
  confidence: "high",
  title: "Test signal",
  rule_id: "TEST",
  category: "test",
  path: "test\u202e.txt",
  line_start: 2,
  line_end: 2,
  evidence: "<script>example</script>",
  references: ["https://example.invalid"],
  recommended_action: "Review",
  explanation: "A test",
  potential_impact: "Example",
  source: "test",
};
function render(findings: Finding[], customize?: (report: Report) => void) {
  const report: Report = {
    schema_version: "1.1",
    status: "partial",
    warning: "No guarantee of safety",
    findings,
    dependencies: [],
    inventory: { languages: {}, files: [] },
    skipped: [{ path: "test", reason: "unsupported" }],
    coverage: {
      files_found: 1,
      directories_found: 0,
      bytes_read: 5,
      text_files_analyzed: 1,
      skipped_entries: 1,
      stopped_reason: "file_limit",
      duration_ms: 5,
    },
  };
  customize?.(report);
  return renderToStaticMarkup(
    <Results
      id={7}
      report={report}
      target={{ mode: "scan", value: "C:/example" }}
      onAdjustLimits={() => {}}
      onLookup={() => {
        throw new Error("unexpected lookup");
      }}
      canScan
    />,
  );
}
test("severity controls count every match before grouping the review list", () => {
  const local = { ...finding, references: [] };
  const html = render([
    local,
    { ...local, id: "F2", line_start: 3, line_end: 3 },
    { ...finding, id: "F3", severity: "high" },
  ]);
  const controls = html
    .split('aria-label="Filter by severity"')[1]
    .split("</div>")[0];
  expect(controls).toContain('aria-pressed="true">All <strong>3</strong>');
  expect(controls).toContain("medium<strong>2</strong>");
  expect(controls).toContain("high<strong>1</strong>");
  expect(html).toContain("2 matches");
});

test("untrusted evidence stays inert and directional controls are visible", () => {
  const output = render([finding]);
  expect(output).toContain("&lt;script&gt;example&lt;/script&gt;");
  expect(output).toContain("test\\u202e.txt:2");
  expect(output).not.toContain("<script>");
  expect(output).not.toContain('href="https://example.invalid');
});
test("paths and evidence expose invisible separators without creating links or rows", () => {
  const path = "demo\u2028part\u2029a\u2060b\u206f.txt";
  const escaped = "demo\\u2028part\\u2029a\\u2060b\\u206f.txt";
  const review = render([
    {
      ...finding,
      path,
      evidence: "one\u2028two",
      references: ["https://example.invalid/\u2060demo"],
    },
  ]);
  const table = renderToStaticMarkup(
    <Rows headers={["Path"]} rows={[[path]]} />,
  );
  for (const output of [review, table]) {
    expect(output).toContain(escaped);
    expect(output).not.toContain(path);
  }
  expect(review).toContain("one\\u2028two");
  expect(review).toContain("https://example.invalid/\\u2060demo");
  expect(review).not.toContain('href="https://example.invalid');
});
test("export choices describe scope, privacy and partial coverage", () => {
  const output = render([finding]);
  for (const label of [
    "Export report",
    "Plain text (.txt)",
    "JSON (.json)",
    "regardless of filters",
    "Partial scan.",
    "Review before sharing.",
  ])
    expect(output).toContain(label);
  expect(output).not.toContain("Report saved");
});

test("adjacent findings share a review row and retain each location and all export counts", () => {
  const entries = [2, 3, 4].map((line) => ({
    ...finding,
    references: [],
    path: "vendor/demo.js",
    id: "F" + line,
    line_start: line,
    line_end: line,
    evidence: "<marker" + line + ">",
  }));
  const output = render(entries);
  expect(output).toContain("3 matches");
  expect(output).toContain("3 findings");
  expect(output).toContain("suggests third-party code");
  for (const line of [2, 3, 4]) {
    expect(output).toContain("F" + line + " · vendor/demo.js:" + line);
    expect(output).toContain("&lt;marker" + line + "&gt;");
  }
  for (const change of [
    { path: "tests/demo.js" },
    { source: "other" },
    { confidence: "low" },
    { rule_id: "OTHER" },
    { line_start: 6 },
    { line_start: null },
    { references: ["https://example.invalid"] },
  ]) {
    expect(render([entries[0], { ...entries[1], ...change }])).not.toContain(
      "2 matches",
    );
  }
});
test("empty partial results retain the warning and coverage reason", () => {
  const output = render([]);
  for (const message of [
    "1 file · 0 folders",
    "Partial scan",
    "No guarantee of safety",
    "file limit",
    "No findings recorded",
  ])
    expect(output).toContain(message);
});

test("file stops distinguish known snapshot totals from unknown local remainders", () => {
  expect(render([])).toContain("remaining count is unknown");
  const output = render([], (report) => {
    report.coverage.snapshot_files = 25;
    report.skipped = [{ path: "test", reason: "file_limit" }];
  });
  expect(output).toContain("1 of 25 files inventoried");
  expect(output).toContain("Increase File count to at least 25");
  expect(output).toContain("Adjust scan limits");
  expect(output).not.toContain("other skip");
  const large = render([], (report) => {
    report.coverage.snapshot_files = 500001;
  });
  expect(large).toContain("smaller local folders");
  expect(large).not.toContain("Increase File count");
});

test("combined entry limit advice accounts for the largest profile", () => {
  const stopped = (max_entries: number) =>
    render([], (report) => {
      report.coverage.stopped_reason = "entry_limit";
      report.limits = {
        max_entries,
        max_files: 500000,
        max_seconds: 1800,
        max_file_bytes: 8388608,
      };
    });
  expect(stopped(750000)).toContain("Choose a larger scan profile");
  const largest = stopped(1050000);
  expect(largest).not.toContain("Choose a larger");
  expect(largest).toContain("Inspect smaller local folders separately");
});

test("binary exclusions, size limits and parser failures stay distinct", () => {
  const output = render([], (report) => {
    report.coverage.stopped_reason = null;
    report.skipped = [
      "binary",
      "file_size_limit",
      "syntax_node_limit",
      "line_limit",
    ].map((reason, i) => ({ path: String(i), reason }));
    report.osv = {
      results: { sample: { status: "lookup_failed" } },
      omitted_findings: 2,
    };
  });
  expect(output).toContain("1 binary file excluded");
  expect(output).toContain("1 file over the file size limit");
  expect(output).toContain("1 file exceeded a line or script length limit");
  expect(output).toContain("1 file with incomplete syntax checks");
  expect(output).toContain("1 OSV lookup failed");
  expect(output).toContain("2 advisory findings omitted");
  const coverage = output
    .split('aria-label="Coverage details"')[1]
    .split("</section>")[0];
  expect(coverage).not.toContain("<strong>");
});

test("paged inventory coverage uses summary counts without loading any rows", () => {
  const output = render([], (report) => {
    report.coverage.stopped_reason = null;
    report.skipped = [];
    report.coverage.skip_counts = {
      binary: 180,
      excluded_directory: 3,
      line_limit: 210,
      parser_failure: 2,
    };
  });
  expect(output).toContain("180 binary files excluded");
  expect(output).toContain("3 folders excluded by choice");
  expect(output).toContain("210 files exceeded a line or script length limit");
  expect(output).toContain("2 files with incomplete syntax checks");
  expect(output).not.toContain("other skip");
});
