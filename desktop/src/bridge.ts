import { invoke, Channel } from "@tauri-apps/api/core";
import type { Target, Settings, Report, Rule, Summary } from "./model";

export type Progress = {
  stage: string;
  files: number;
  received?: number | null;
  total?: number | null;
  elapsed_ms?: number | null;
};
export const chooseFolder = () => invoke<string | null>("choose_folder");
export const getRules = () => invoke<Rule[]>("rules");
export const historyList = () => invoke<Summary[]>("history");
export const clearHistory = () => invoke<void>("clear_history");
type Detail = Report["inventory"]["files"][number] | Report["skipped"][number];
export const reportPage = (
  id: number,
  kind: "F" | "S",
  start: number,
  query: string,
) => invoke<Detail[]>("report_page", { id, kind, start, query });
export type ReportFormat = "text" | "json";
export const exportReport = (id: number, format: ReportFormat) =>
  invoke<boolean>("export_report", { id, format });
export const cancelScan = (id: number) =>
  invoke<boolean>("cancel_scan", { id });
export function inspect(
  id: number,
  target: Target,
  settings: Settings,
  coordinates: string[],
  onEvent: (event: Progress) => void,
) {
  const progress = new Channel<Progress>();
  progress.onmessage = onEvent;
  return invoke<{ report: Report; saved: boolean }>("inspect", {
    id,
    request: {
      ...settings,
      mode: target.mode,
      value: target.value,
      coordinates,
    },
    progress,
  });
}
