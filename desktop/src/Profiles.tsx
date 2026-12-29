import { Check } from "lucide-react";
import {
  entryLimit,
  fields,
  profileNames,
  profiles,
  selectProfile,
  type Profile,
  type Settings,
} from "./model";

export function Profiles({
  settings,
  change,
  local = false,
}: {
  settings: Settings;
  change: (next: Settings) => void;
  local?: boolean;
}) {
  const customized = fields.some(
    ([key]) => settings[key] !== profiles[settings.profile][key],
  );
  return (
    <div className="profilePicker">
      <div className="row">
        <strong>Scan profile</strong>
        {customized && (
          <small>
            Custom limits · Select a profile to restore its defaults
          </small>
        )}
      </div>
      <div className="profiles" role="group" aria-label="Scan profile">
        {(Object.keys(profiles) as Profile[]).map((key) => {
          const active = key === settings.profile;
          const p = active ? settings : profiles[key];
          return (
            <button
              key={key}
              type="button"
              aria-label={profileNames[key]}
              aria-pressed={active}
              onClick={() => change(selectProfile(settings, key))}
            >
              <span>
                {profileNames[key]}
                {active && <Check aria-hidden="true" />}
              </span>
              <small>
                {p.maxFiles.toLocaleString()} files ·{" "}
                {local
                  ? p.seconds % 60 === 0
                    ? p.seconds / 60 + " min"
                    : p.seconds + "s"
                  : p.downloadMB === 1024
                    ? "1 GiB"
                    : p.downloadMB + " MiB"}
              </small>
            </button>
          );
        })}
      </div>
      <small>
        Up to {entryLimit(settings).toLocaleString()} files and folders
        combined.
        {settings.profile !== "standard" &&
          " Larger scans can use more memory and temporary disk space."}
      </small>
      {settings.excludeGenerated && (
        <small>Build and dependency folders are excluded.</small>
      )}
    </div>
  );
}
