import { useEffect, useState } from "react";
import { reportPage } from "./bridge";
import { ExportReport } from "./ExportReport";
import { Coverage } from "./Coverage";
import {
  Search,
  ShieldAlert,
  FileText,
  Package,
  FolderTree,
  AlertTriangle,
  Globe,
  ChevronRight,
} from "lucide-react";
import {
  type Rule,
  type Report,
  type Target,
  title,
  filtered,
  severity,
  safeText,
  readable,
  reviewRows,
  pathHint,
  dependencySummary,
  profileNames,
  bytes,
  count,
} from "./model";

function Review({ items }: { items: Rule[] }) {
  const [q, query] = useState(""),
    [level, filter] = useState(""),
    [limit, more] = useState(50);
  const [selected, select] = useState<Rule>();
  const list = reviewRows(filtered(items, q, level));
  const current = list.find((row) => row.item === selected) ?? list[0];
  const chosen = current?.item;
  const f = current?.matches[0];
  function selectLevel(value: string) {
    filter(value === level ? "" : value);
    more(50);
  }
  return (
    <>
      <div className="levels" role="group" aria-label="Filter by severity">
        <button aria-pressed={!level} onClick={() => selectLevel("")}>
          All <strong>{items.length}</strong>
        </button>
        {severity.map((s) => (
          <button
            key={s}
            aria-pressed={level === s}
            onClick={() => selectLevel(s)}
          >
            <span className={"signal " + s} aria-hidden="true" />
            {s}
            <strong>{items.filter((x) => x.severity === s).length}</strong>
          </button>
        ))}
      </div>
      <div className="entry">
        <Search />
        <input
          aria-label="Search rules or findings"
          placeholder="Search by title, rule, category or path"
          value={q}
          onChange={(e) => {
            query(e.target.value);
            more(50);
          }}
        />
      </div>
      {!chosen ? (
        <div className="panel block">
          {items.length
            ? "No matches for these filters."
            : "No findings recorded. Check scan coverage for skipped files and limitations."}
        </div>
      ) : (
        <div className="split panel">
          <div
            className="list"
            role="group"
            aria-label="Matching rules and findings"
          >
            {list.slice(0, limit).map(({ item: r, matches }, i) => (
              <button
                key={i}
                aria-pressed={r === chosen}
                onClick={() => select(r)}
              >
                <div className="ruleMeta">
                  <span className={"badge " + r.severity}>{r.severity}</span>
                  <code>{r.rule_id}</code>
                  {matches.length > 1 &&
                    " · " + matches.length.toLocaleString() + " matches"}
                </div>
                <strong>{r.title}</strong>
                {"path" in r && <small>{safeText(String(r.path))}</small>}
              </button>
            ))}
            {limit < list.length && (
              <button onClick={() => more(limit + 50)}>Show more</button>
            )}
          </div>
          <article
            className="detail"
            key={f?.id || chosen.rule_id}
            aria-label={chosen.title}
          >
            <div className="ruleMeta">
              <span className={"badge " + chosen.severity}>
                {chosen.severity}
              </span>
              <code>{chosen.rule_id}</code>
              <span>{chosen.confidence} confidence</span>
            </div>
            <h2>{chosen.title}</h2>
            <p>{chosen.explanation}</p>
            {f && (
              <>
                <h3>
                  <FileText /> Evidence
                </h3>
                {pathHint(f.path) && <p>{pathHint(f.path)}</p>}
                {current.matches.map((match) => (
                  <div className="evidence" key={match.id}>
                    <code>
                      {safeText(match.id)} · {safeText(match.path)}
                      {match.line_start ? ":" + match.line_start : ""}
                      {match.line_end && match.line_end !== match.line_start
                        ? "–" + match.line_end
                        : ""}
                    </code>
                    <pre>{safeText(match.evidence)}</pre>
                  </div>
                ))}
              </>
            )}
            <h3>Potential impact</h3>
            <p>{chosen.potential_impact}</p>
            <h3>Recommended action</h3>
            <p>{chosen.recommended_action}</p>
            {f && (
              <small>
                {f.source} {f.references.map((s) => safeText(s)).join(" · ")}
              </small>
            )}
          </article>
        </div>
      )}
    </>
  );
}
export function Catalog({ rules }: { rules: Rule[] }) {
  return (
    <>
      <h1 className="pageTitle">Detection rules</h1>
      <p>
        {rules.length} built-in rules. Select a rule to review what it detects.
      </p>
      <Review items={rules} />
    </>
  );
}
export function Rows({
  rows = [],
  headers,
  page,
}: {
  rows?: string[][];
  headers: string[];
  page?: { id: number; kind: "F" | "S"; total: number };
}) {
  const [q, query] = useState(""),
    [n, more] = useState(100);
  const [loaded, setLoaded] = useState<string[][] | null>(null);
  const [failed, setFailed] = useState(false);
  const start = n - 100;
  const id = page?.id,
    kind = page?.kind;
  const needle = q.trim().toLowerCase();
  useEffect(() => {
    if (id === undefined || !kind) return;
    let cancelled = false;
    setLoaded(null);
    setFailed(false);
    const delay = setTimeout(
      () => {
        reportPage(id, kind, start, needle)
          .then((items) => {
            if (!cancelled)
              setLoaded(
                items.map((row) =>
                  "reason" in row
                    ? [row.path, readable(row.reason)]
                    : [
                        row.path,
                        row.language || "—",
                        bytes(row.size_bytes),
                        row.roles.join(", "),
                      ],
                ),
              );
          })
          .catch(() => {
            if (!cancelled) setFailed(true);
          });
      },
      needle ? 220 : 0,
    );
    return () => {
      cancelled = true;
      clearTimeout(delay);
    };
  }, [id, kind, start, needle]);
  const filtered = page
    ? (loaded ?? [])
    : needle
      ? rows.filter((row) =>
          row.some((cell) => safeText(cell).toLowerCase().includes(needle)),
        )
      : rows;
  return (
    <>
      <div className="entry">
        <Search />
        <input
          aria-label="Search rows"
          maxLength={256}
          value={q}
          placeholder="Filter results"
          onChange={(e) => {
            query(e.target.value);
            more(100);
          }}
        />
      </div>
      <div className="panel tableWrap">
        {page ? (
          <div className="row pageControls">
            <p className="grow" role="status">
              {failed
                ? "Could not load this page."
                : !loaded
                  ? "Loading rows…"
                  : filtered.length
                    ? (start + 1).toLocaleString() +
                      "–" +
                      (
                        start + Math.min(100, filtered.length)
                      ).toLocaleString() +
                      (needle
                        ? " matching rows"
                        : " of " + page.total.toLocaleString())
                    : "No matching rows"}
            </p>
            <button
              className="outline"
              disabled={!start}
              onClick={() => more(n - 100)}
            >
              Previous
            </button>
            <button
              className="outline"
              disabled={filtered.length <= 100}
              onClick={() => more(n + 100)}
            >
              Next
            </button>
          </div>
        ) : (
          <p role="status">
            {Math.min(n, filtered.length).toLocaleString()} of{" "}
            {filtered.length.toLocaleString()} matching rows
          </p>
        )}
        <table>
          <thead>
            <tr>
              {headers.map((label) => (
                <th scope="col" key={label}>
                  {label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {filtered.slice(0, page ? 100 : n).map((row, i) => (
              <tr key={i}>
                {row.map((col, j) => (
                  <td key={j}>{safeText(col)}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
        {!page && !filtered.length && (
          <div className="empty">No entries to display.</div>
        )}
        {!page && n < filtered.length && (
          <button className="outline" onClick={() => more(n + 100)}>
            Show more
          </button>
        )}
      </div>
    </>
  );
}
const sections = {
  Findings: ShieldAlert,
  Dependencies: Package,
  Inventory: FolderTree,
  Skipped: AlertTriangle,
};
type Section = keyof typeof sections;
export function Results({
  id,
  target,
  report,
  onLookup,
  onAdjustLimits,
  canScan,
}: {
  id: number;
  target: Target;
  report: Report;
  onLookup: (keys: string[]) => void;
  onAdjustLimits?: () => void;
  canScan: boolean;
}) {
  const [tab, set] = useState<Section>("Findings"),
    [keys, pick] = useState<string[]>([]);
  const [packageQuery, setPackageQuery] = useState("");
  const [packageLimit, setPackageLimit] = useState(100);
  const packages =
    tab === "Dependencies"
      ? (report.osv_preview?.filter((key) =>
          key.toLowerCase().includes(packageQuery.trim().toLowerCase()),
        ) ?? [])
      : [];
  const c = report.coverage;
  return (
    <>
      <div className="row reportTitle">
        <h1 className="grow">{safeText(title(target))}</h1>
        <strong className={report.status === "partial" ? "warning" : ""}>
          {report.status === "partial" ? "Partial scan" : "Scan complete"}
        </strong>
        <ExportReport key={id} id={id} report={report} />
      </div>
      <p>
        {report.profile && profileNames[report.profile] + " · "}
        {count(c.files_found, "file")} · {count(c.directories_found, "folder")}{" "}
        · {c.text_files_analyzed} analyzed as text · {bytes(c.bytes_read)} read
        · {c.duration_ms} ms
      </p>
      <div className="privacy">
        <ShieldAlert />
        {report.warning}
      </div>
      <Coverage report={report} onAdjust={onAdjustLimits} />
      {report.source && (
        <details className="snapshot">
          <summary>GitHub snapshot details</summary>
          <p>Default branch · {safeText(report.source.repository)}</p>
          {report.source.download_bytes != null && (
            <p>
              {bytes(report.source.download_bytes)} downloaded
              {report.source.download_ms != null &&
                " in " + (report.source.download_ms / 1000).toFixed(2) + "s"}
            </p>
          )}
          <code>SHA-256 {safeText(report.source.archive_sha256)}</code>
        </details>
      )}
      <div className="tabs resultsTabs">
        {(Object.keys(sections) as Section[]).map((key, i) => {
          const Icon = sections[key];
          return (
            <button
              key={key}
              aria-pressed={key === tab}
              onClick={() => set(key)}
            >
              <Icon />
              {key}{" "}
              {
                [
                  report.findings.length,
                  report.dependencies.length,
                  c.files_found,
                  c.skipped_entries,
                ][i]
              }
            </button>
          );
        })}
      </div>
      {tab === "Findings" ? (
        <Review items={report.findings} />
      ) : tab === "Dependencies" ? (
        <>
          {report.dependencies.length > 0 && (
            <p>{dependencySummary(report.dependencies)}</p>
          )}
          {!!report.osv_preview?.length && (
            <p>
              {count(report.osv_preview.length, "distinct exact version")}{" "}
              eligible for optional OSV checks. No lookup has been sent for this
              scan.
            </p>
          )}
          {!!report.osv_preview?.length && (
            <details className="panel block">
              <summary>
                <Globe /> Check selected versions with OSV <ChevronRight />
              </summary>
              <p>
                Rescan this target and send only the selected ecosystems, names
                and exact versions to api.osv.dev. Choose up to 50 public
                packages. OSV can see your IP address. GitHub targets will be
                downloaded again.
              </p>
              <div className="entry">
                <Search />
                <input
                  aria-label="Filter eligible OSV packages"
                  placeholder="Filter eligible packages"
                  value={packageQuery}
                  onChange={(event) => {
                    setPackageQuery(event.target.value);
                    setPackageLimit(100);
                  }}
                />
              </div>
              <div className="coordinates">
                {packages.length === 0 && <p>No matching packages.</p>}
                {packages.slice(0, packageLimit).map((k) => (
                  <label key={k} className="row">
                    <input
                      type="checkbox"
                      disabled={!keys.includes(k) && keys.length >= 50}
                      checked={keys.includes(k)}
                      onChange={(e) =>
                        pick(
                          e.target.checked
                            ? [...keys, k]
                            : keys.filter((v) => v !== k),
                        )
                      }
                    />
                    {safeText(k)}
                  </label>
                ))}
                {packages.length > packageLimit && (
                  <button
                    className="outline"
                    onClick={() => setPackageLimit(packageLimit + 100)}
                  >
                    Show more packages
                  </button>
                )}
              </div>
              {keys.length > 0 && (
                <>
                  <p>Selected for transmission to OSV</p>
                  <button className="link" onClick={() => pick([])}>
                    Clear selection
                  </button>
                  <ul className="selected-packages">
                    {keys.map((key) => (
                      <li key={key}>
                        <button
                          onClick={() => pick(keys.filter((k) => k !== key))}
                          aria-label={"Remove " + key}
                        >
                          {safeText(key)} ×
                        </button>
                      </li>
                    ))}
                  </ul>
                </>
              )}
              <button
                className="primary"
                disabled={!canScan || !keys.length}
                onClick={() => onLookup(keys)}
              >
                Rescan and send {keys.length} to OSV
              </button>
            </details>
          )}
          <Rows
            key={tab}
            headers={[
              "Ecosystem",
              "Package",
              "Version",
              "Manifest",
              "Status",
              "Advisories",
            ]}
            rows={report.dependencies.map((d) => [
              d.ecosystem,
              d.name,
              d.version || "Unresolved",
              d.path,
              readable(d.status),
              d.osv_key
                ? report.osv?.results[d.osv_key]?.ids?.join(", ") || ""
                : "",
            ])}
          />
        </>
      ) : tab === "Inventory" ? (
        <Rows
          key={tab}
          headers={["Path", "Language", "Size", "Roles"]}
          page={{ id, kind: "F", total: c.files_found }}
        />
      ) : (
        <Rows
          key={tab}
          headers={["Path", "Reason"]}
          page={{ id, kind: "S", total: c.skipped_entries }}
        />
      )}
    </>
  );
}
