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
function render(findings: Finding[]) {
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
  return renderToStaticMarkup(
    <Results
      id={7}
      report={report}
      target={{ mode: "scan", value: "C:/example" }}
      onLookup={() => {
        throw new Error("unexpected lookup");
      }}
      canScan
    />,
  );
}
test("untrusted evidence stays inert and directional controls are visible", () => {
  const output = render([finding]);
  expect(output).toContain("&lt;script&gt;example&lt;/script&gt;");
  expect(output).toContain("test\\u202e.txt:2");
  expect(output).not.toContain("<script>");
  expect(output).not.toContain('href="https://example.invalid');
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
