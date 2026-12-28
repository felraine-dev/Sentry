import { invoke, Channel } from "@tauri-apps/api/core";
import type { Target, Settings, Report, Rule, Summary } from "./model";

export type Progress = { stage: string; files: number };
export const chooseFolder = () => invoke<string | null>("choose_folder");
export const getRules = () => invoke<Rule[]>("rules");
export const historyList = () => invoke<Summary[]>("history");
export const clearHistory = () => invoke<void>("clear_history");
export function inspect(
  target: Target,
  settings: Settings,
  coordinates: string[],
  onEvent: (event: Progress) => void,
) {
  const progress = new Channel<Progress>();
  progress.onmessage = onEvent;
  return invoke<{ report: Report; saved: boolean }>("inspect", {
    request: {
      ...settings,
      mode: target.mode,
      value: target.value,
      coordinates,
    },
    progress,
  });
}
