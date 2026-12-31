import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  ScanLine,
  History,
  BookOpen,
  Settings2,
  FolderOpen,
  Github,
  ChevronRight,
  ArrowRight,
  SlidersHorizontal,
  LockKeyhole,
  FileCheck2,
  CircleHelp,
  RefreshCw,
  Trash2,
  LoaderCircle,
  X,
} from "lucide-react";
import "@fontsource-variable/inter";
import { version as appVersion } from "../package.json";
import "./style.css";
import mark from "../mark.svg";
import { Hero } from "./Hero";
import { Profiles } from "./Profiles";
import { Results, Catalog } from "./Results";
import {
  defaults,
  fields,
  limitsValid,
  restorePreferences,
  count,
  progressDetail,
  safeText,
  title,
  valid,
  type Target,
  type Settings,
  type Report,
  type Summary,
  type Rule,
} from "./model";
import {
  chooseFolder,
  cancelScan,
  getRules,
  historyList,
  inspect,
  clearHistory,
  type Progress,
} from "./bridge";

const navigation = {
  "New scan": ScanLine,
  "Scan results": FileCheck2,
  History,
  "Detection rules": BookOpen,
  Settings: Settings2,
  About: CircleHelp,
};
type Page = keyof typeof navigation;
function initial(): Settings {
  try {
    return restorePreferences(localStorage.getItem("preferences"));
  } catch {
    return defaults;
  }
}
function Limits({
  settings,
  change,
}: {
  settings: Settings;
  change: (s: Settings) => void;
}) {
  return (
    <>
      <div className="limits">
        {fields.map(([key, label, max]) => (
          <label key={key}>
            {label}
            <input
              type="number"
              min={1}
              max={max}
              value={settings[key] || ""}
              onChange={(e) =>
                change({ ...settings, [key]: Number(e.target.value) })
              }
            />
            <small>1–{max.toLocaleString()}</small>
          </label>
        ))}
      </div>
      <label className="row exclude">
        <input
          type="checkbox"
          checked={settings.excludeGenerated}
          onChange={(e) =>
            change({ ...settings, excludeGenerated: e.target.checked })
          }
        />
        <span>
          Exclude build and dependency folders
          <small>
            Skips node_modules, .venv, __pycache__, dist, build, target and
            vendor. These folders can contain risks.
          </small>
        </span>
      </label>
    </>
  );
}
function Running({
  progress,
  target,
  stopping,
  cancel,
}: {
  progress: Progress;
  target: Target;
  stopping: boolean;
  cancel: () => void;
}) {
  const [seconds, set] = useState(0);
  const detail = progressDetail(progress);
  useEffect(() => {
    const start = performance.now();
    const t = setInterval(
      () => set(Math.floor((performance.now() - start) / 1000)),
      1000,
    );
    return () => clearInterval(t);
  }, []);
  return (
    <section className="panel running">
      <div className="scanStamp" aria-hidden="true">
        <img src={mark} alt="" />
        <LoaderCircle className="spin" />
      </div>
      <h1 role="status">
        {stopping
          ? "Stopping scan…"
          : (
              {
                preparing: "Preparing scanner",
                starting: "Starting scanner",
                contacting: "Contacting GitHub",
                waiting: "Waiting for GitHub’s snapshot",
                downloading: "Downloading snapshot",
                validating: "Validating archive",
                indexing: "Checking archive entries",
                inspecting: "Inspecting files",
                advisories: "Checking advisories",
              } as Record<string, string>
            )[progress.stage] || "Scanning"}
      </h1>
      <p className="scanPath">{safeText(title(target))}</p>
      <p className="scanTime">
        {detail && detail + " · "}
        {seconds}s elapsed
      </p>
      {progress.stage === "downloading" && !!progress.total && (
        <progress
          aria-label="Snapshot download"
          max={progress.total}
          value={progress.received ?? 0}
        />
      )}
      {progress.stage === "inspecting" && !!progress.total && (
        <progress
          aria-label="Snapshot inventory"
          max={progress.total}
          value={progress.files}
        />
      )}
      <button
        className="outline stop"
        disabled={stopping || progress.stage === "preparing"}
        onClick={cancel}
      >
        <X /> {stopping ? "Cancelling…" : "Cancel scan"}
      </button>
    </section>
  );
}

function App() {
  const [page, setPage] = useState<Page>("New scan"),
    [target, setTarget] = useState<Target>({ mode: "scan", value: "" });
  const [settings, setSettings] = useState(initial),
    [expanded, expand] = useState(false);
  const [records, setRecords] = useState<Summary[]>([]),
    [rules, setRules] = useState<Rule[]>([]);
  const [result, setResult] = useState<{
    id: number;
    report: Report;
    target: Target;
  } | null>(null);
  const [progress, setProgress] = useState<Progress | null>(null),
    [error, setError] = useState(""),
    [confirm, setConfirm] = useState(false);
  const active = useRef<number | null>(null);
  const [stopping, setStopping] = useState(false);
  const [cancelled, setCancelled] = useState(false);
  const [ready, setReady] = useState<"Starting" | "Ready" | "Unavailable">(
    "Starting",
  );
  const local = target.mode === "scan";
  const inRange = limitsValid(settings);
  function configure(next: Settings) {
    setSettings(next);
    if (limitsValid(next)) {
      try {
        localStorage.setItem("preferences", JSON.stringify(next));
      } catch {
        setError("Preferences could not be saved on this device.");
      }
    }
  }
  function navigate(next: Page) {
    setCancelled(false);
    setPage(next);
    setConfirm(false);
    setError("");
    document.querySelector("main")?.scrollTo(0, 0);
  }
  function reload() {
    historyList()
      .then(setRecords)
      .catch(() => setError("Local scan history is unavailable."));
  }
  useEffect(() => {
    getRules()
      .then((r) => {
        setRules(r);
        setReady("Ready");
      })
      .catch(() => {
        setReady("Unavailable");
        setError(
          "Scanner unavailable. Keep sentry-engine.exe beside Sentry and reopen the app.",
        );
      });
    reload();
  }, []);
  async function cancel() {
    const id = active.current;
    if (id === null || stopping) return;
    setStopping(true);
    try {
      await cancelScan(id);
    } catch {
      if (active.current !== id) return;
      setStopping(false);
      setError("Could not stop the scan. Please retry.");
    }
  }
  async function start(t: Target, coordinates: string[] = []) {
    if (active.current !== null || !valid(t) || !inRange || ready !== "Ready")
      return;
    const id = crypto.getRandomValues(new Uint32Array(1))[0];
    active.current = id;
    setCancelled(false);
    setStopping(false);
    setTarget(t);
    setError("");
    setProgress({ stage: "preparing", files: 0 });
    try {
      const { report, saved } = await inspect(
        id,
        t,
        settings,
        coordinates,
        (event) => {
          if (active.current === id) setProgress(event);
        },
      );
      setResult({ id, target: t, report });
      navigate("Scan results");
      if (settings.history) {
        if (saved) reload();
        else setError("Scan complete. The history summary could not be saved.");
      }
    } catch (err) {
      if (err === "scan_cancelled") {
        setError("");
        setCancelled(true);
        document.querySelector("main")?.scrollTo(0, 0);
        return;
      }
      setError(
        typeof err === "string"
          ? safeText(err)
          : "The scanner could not finish. Check the target and try again.",
      );
    } finally {
      active.current = null;
      setProgress(null);
    }
  }
  async function browse() {
    try {
      const value = await chooseFolder();
      if (value) setTarget({ mode: "scan", value });
    } catch {
      setError("Unable to open the folder picker. Enter the full folder path.");
    }
  }
  const recent = (all: boolean) => (
    <>
      <div className={all ? "historyTitle row" : "sectionTitle"}>
        {all ? (
          <h1 className="grow pageTitle">Scan history</h1>
        ) : (
          <h2>Recent scans</h2>
        )}
        {!all && records.length > 0 && (
          <button className="link" onClick={() => navigate("History")}>
            View all <ArrowRight />
          </button>
        )}
        {all && records.length > 0 && (
          <button className="outline" onClick={() => setConfirm(true)}>
            <Trash2 />
            Clear history
          </button>
        )}
      </div>
      {confirm && (
        <div className="row notice">
          Delete all saved summaries from this device?
          <button className="outline" onClick={() => setConfirm(false)}>
            Cancel
          </button>
          <button
            className="outline"
            onClick={async () => {
              try {
                await clearHistory();
                setRecords([]);
                setConfirm(false);
              } catch {
                setError("Could not clear history.");
              }
            }}
          >
            Delete all
          </button>
        </div>
      )}
      <section className="panel history">
        {records.length === 0 ? (
          <div className="empty row">
            <span className="tile">
              <History />
            </span>
            <div className="grow">
              <strong>
                {settings.history
                  ? "No scans recorded yet"
                  : "Scan history is off"}
              </strong>
              <p>
                {settings.history
                  ? "Your next scan summary will appear here."
                  : "Save up to 20 scan summaries on this device."}
              </p>
            </div>
            {!settings.history && (
              <button className="link" onClick={() => navigate("Settings")}>
                Manage history <ChevronRight />
              </button>
            )}
          </div>
        ) : (
          records.slice(0, all ? 20 : 3).map((item) => (
            <div key={item.id} className="row record">
              {item.mode === "github" ? <Github /> : <FolderOpen />}
              <div className="grow min-w-0">
                <strong>{safeText(title(item))}</strong>
                <p>
                  {new Date(item.date).toLocaleString()} · {item.status} ·{" "}
                  {count(item.files, "file")} ·{" "}
                  {count(item.findings, "finding")}
                </p>
              </div>
              <button
                className="outline"
                onClick={() => {
                  setTarget({ mode: item.mode, value: item.value });
                  navigate("New scan");
                }}
              >
                <RefreshCw />
                Reuse target
              </button>
            </div>
          ))
        )}
      </section>
    </>
  );
  return (
    <div className="layout">
      <aside>
        <div className="brand">
          <img src={mark} alt="" />
          <span>Sentry</span>
        </div>
        <nav aria-label="Sentry">
          {(Object.keys(navigation) as Page[]).map((key) => {
            if (key === "Scan results" && !result) return null;
            const Icon = navigation[key];
            return (
              <button
                key={key}
                aria-label={key}
                aria-current={page === key ? "page" : undefined}
                disabled={!!progress}
                onClick={() => navigate(key)}
              >
                <Icon />
                {key}
                {key === "Detection rules" && rules.length > 0 && (
                  <span className="ruleCount" aria-hidden="true">
                    {rules.length}
                  </span>
                )}
              </button>
            );
          })}
        </nav>
        <div className="engine">
          <div className="row">
            <i data-ready={ready} />
            Engine {ready.toLowerCase()}
          </div>
          <small>{`Sentry Desktop · v${appVersion}`}</small>
        </div>
      </aside>
      <main>
        {!progress && (page === "New scan" || page === "About") && (
          <Hero title={page === "New scan" ? page : "About Sentry"} />
        )}
        <div className="content">
          {cancelled && (
            <div className="row cancelled" role="status">
              <span className="grow">
                Scan cancelled. No new report or history entry was saved.
              </span>
              <button
                aria-label="Dismiss cancellation"
                onClick={() => setCancelled(false)}
              >
                <X />
              </button>
            </div>
          )}
          {error && (
            <div className="row notice" role="alert">
              <span className="grow">{error}</span>
              <button aria-label="Dismiss" onClick={() => setError("")}>
                <X />
              </button>
            </div>
          )}
          {progress ? (
            <Running
              progress={progress}
              target={target}
              stopping={stopping}
              cancel={cancel}
            />
          ) : page === "New scan" ? (
            <>
              <section className="setup" aria-label="Scan configuration">
                <div
                  className="tabs sourceTabs"
                  role="group"
                  aria-label="Repository source"
                >
                  {(["scan", "github"] as const).map((mode) => (
                    <button
                      key={mode}
                      aria-pressed={mode === target.mode}
                      onClick={() => {
                        if (mode !== target.mode)
                          setTarget({ mode, value: "" });
                        setError("");
                      }}
                    >
                      {mode === "scan" ? (
                        <>
                          <FolderOpen />
                          Local folder
                        </>
                      ) : (
                        <>
                          <Github />
                          GitHub URL
                        </>
                      )}
                    </button>
                  ))}
                </div>
                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    start(target);
                  }}
                >
                  <div className="row source">
                    <div className="entry grow">
                      {local ? <FolderOpen /> : <Github />}
                      <input
                        aria-label={
                          local ? "Repository folder" : "Public GitHub URL"
                        }
                        spellCheck={false}
                        autoComplete="off"
                        value={target.value}
                        onChange={(e) =>
                          setTarget({ ...target, value: e.target.value })
                        }
                        placeholder={
                          local
                            ? "Choose a folder or paste its full path"
                            : "https://github.com/owner/repository"
                        }
                      />
                      {local && (
                        <button
                          type="button"
                          className="outline"
                          onClick={browse}
                        >
                          Browse
                        </button>
                      )}
                    </div>
                    <button
                      className="primary startScan"
                      disabled={!valid(target) || !inRange || ready !== "Ready"}
                    >
                      Start scan <ArrowRight />
                    </button>
                  </div>
                  {target.value && !valid(target) && (
                    <p className="warning">
                      {local
                        ? "Enter a full local path, including the drive letter."
                        : "Use the HTTPS URL of a public GitHub repository."}
                    </p>
                  )}
                  <div className="privacy">
                    <LockKeyhole />
                    {local
                      ? "Local scans run offline. Your files stay on this device."
                      : "GitHub receives the repository name and your IP address. Analysis runs locally."}
                  </div>
                  <Profiles
                    settings={settings}
                    change={configure}
                    local={local}
                    controls={
                      <div className="options">
                        <button
                          type="button"
                          aria-expanded={expanded}
                          onClick={() => expand(!expanded)}
                        >
                          <SlidersHorizontal />
                          Scan limits
                          <ChevronRight
                            className={expanded ? "rotate-90" : ""}
                          />
                        </button>
                      </div>
                    }
                  />
                  {expanded && (
                    <Limits settings={settings} change={configure} />
                  )}
                  {!inRange && (
                    <p className="warning">
                      Check the scan limits. Each value must be a whole number
                      within its range.
                    </p>
                  )}
                </form>
              </section>
              {recent(false)}
            </>
          ) : page === "History" ? (
            recent(true)
          ) : page === "Detection rules" ? (
            <Catalog rules={rules} />
          ) : page === "Settings" ? (
            <>
              <h1 className="pageTitle">Settings</h1>
              <p>
                Changes apply to future scans. Files over the size limit are
                skipped.
              </p>
              <section className="preferences">
                <Profiles settings={settings} change={configure} />
                <Limits settings={settings} change={configure} />
                {!inRange && (
                  <p className="warning">
                    Use whole numbers within the allowed ranges shown in each
                    field.
                  </p>
                )}
                <button
                  className="outline"
                  onClick={() =>
                    configure({ ...defaults, history: settings.history })
                  }
                >
                  Reset limits
                </button>
              </section>
              <section className="preferences">
                <label className="row">
                  <input
                    type="checkbox"
                    checked={settings.history}
                    onChange={(e) =>
                      configure({ ...settings, history: e.target.checked })
                    }
                  />
                  <h2>Save scan history</h2>
                </label>
                <p>
                  Keep the latest 20 targets, dates, statuses and counts in a
                  local SQLite database. Folder paths and GitHub URLs are stored
                  in plain text. Evidence and source files are excluded.
                </p>
                <p>
                  Turning this off stops future saves. Clear existing summaries
                  in History.
                </p>
              </section>
            </>
          ) : page === "About" ? (
            <>
              <section className="about">
                <h2>Sentry Desktop · v{appVersion}</h2>
                <p>
                  Inspect a local folder or a public GitHub snapshot before you
                  run it. Sentry reads files without executing repository code
                  or installing packages.
                </p>
                <p>
                  Findings are signals for review. Check the evidence, severity
                  and confidence before deciding what to run. A scan cannot
                  establish safety.
                </p>
                <p>
                  GitHub scans download a public default branch snapshot.
                  Optional advisory checks share the package names, ecosystems
                  and exact versions you select with OSV.
                </p>
              </section>
            </>
          ) : (
            result && (
              <Results
                {...result}
                onAdjustLimits={() => {
                  setTarget(result.target);
                  expand(true);
                  navigate("New scan");
                }}
                onLookup={(keys) => start(result.target, keys)}
                canScan={inRange}
              />
            )
          )}
        </div>
      </main>
    </div>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
