import { useRef, useState } from "react";
import {
  CheckCircle2,
  Download,
  FileJson,
  FileText,
  LockKeyhole,
  X,
} from "lucide-react";
import { exportReport, type ReportFormat } from "./bridge";
import { count, safeText, type Report } from "./model";

export function ExportReport({ id, report }: { id: number; report: Report }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [format, setFormat] = useState<ReportFormat>("text");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);
  const partial = report.status === "partial";

  async function save() {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      if (await exportReport(id, format)) {
        dialog.current?.close();
        setSaved(true);
      }
    } catch (reason) {
      setError(
        typeof reason === "string"
          ? safeText(reason)
          : "The report could not be saved. Try another folder.",
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="export">
      <button
        className="outline"
        aria-haspopup="dialog"
        onClick={() => {
          setError("");
          setSaved(false);
          dialog.current?.showModal();
        }}
      >
        <Download />
        Export report
      </button>
      {saved && (
        <span className="export-saved" role="status">
          <CheckCircle2 />
          Report saved
        </span>
      )}
      <dialog
        ref={dialog}
        aria-labelledby="export-title"
        aria-describedby="export-note"
        className="report-dialog"
        onCancel={(event) => {
          if (busy) event.preventDefault();
        }}
      >
        <div className="row">
          <h2 id="export-title" className="grow">
            Export report
          </h2>
          <button
            aria-label="Close export"
            disabled={busy}
            onClick={() => dialog.current?.close()}
          >
            <X />
          </button>
        </div>
        <p id="export-note">
          Includes all {count(report.findings.length, "finding")} from this
          scan, regardless of filters.
        </p>
        {partial && (
          <p className="warning">
            Partial scan. The report includes skipped entries and any reason the
            scan stopped early.
          </p>
        )}
        <fieldset disabled={busy}>
          <legend>File format</legend>
          {(["text", "json"] as const).map((value) => {
            const Icon = value === "text" ? FileText : FileJson;
            return (
              <label key={value} className="row format-choice">
                <Icon />
                <span className="grow">
                  <strong>
                    {value === "text" ? "Plain text (.txt)" : "JSON (.json)"}
                  </strong>
                  <small>
                    {value === "text"
                      ? "Review findings, coverage, dependencies and skipped files."
                      : "Full structured report, including the file inventory."}
                  </small>
                </span>
                <input
                  type="radio"
                  name="report-format"
                  checked={format === value}
                  onChange={() => setFormat(value)}
                />
              </label>
            );
          })}
        </fieldset>
        <p className="export-privacy">
          <LockKeyhole />
          Save outside the scanned folder using a new filename. Reports may
          contain sensitive paths and package names. Review before sharing.
        </p>
        {error && (
          <p className="notice" role="alert">
            {error}
          </p>
        )}
        <div className="row export-actions">
          <button
            className="outline"
            disabled={busy}
            onClick={() => dialog.current?.close()}
          >
            Cancel
          </button>
          <button className="primary" disabled={busy} onClick={save}>
            <Download />
            {busy ? "Saving…" : "Save as…"}
          </button>
        </div>
      </dialog>
    </div>
  );
}
