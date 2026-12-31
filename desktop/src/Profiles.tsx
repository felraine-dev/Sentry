import {
  entryLimit,
  fields,
  profileNames,
  profiles,
  selectProfile,
  type Profile,
  type Settings,
} from "./model";

function Layers({ depth }: { depth: number }) {
  return (
    <svg className="layers" viewBox="0 0 42 42" fill="none" aria-hidden="true">
      {Array.from({ length: depth }, (_, index) => (
        <g
          key={index}
          transform={"translate(0 " + (12 + (depth - 1) * 4 - index * 8) + ")"}
        >
          <path
            d="m2 9 19-9 19 9v4l-19 9-19-9Z"
            fill="var(--layer-shadow)"
            stroke="currentColor"
            strokeLinejoin="round"
          />
          <path d="m2 9 19-9 19 9-19 9Z" fill="currentColor" />
          <path d="m21 18 19-9v4l-19 9Z" fill="var(--layer-side)" />
          <path
            d="M9 9 21 3l12 6-12 6Z"
            stroke="var(--layer-shadow)"
            strokeWidth="1.4"
          />
        </g>
      ))}
    </svg>
  );
}

export function Profiles({
  settings,
  change,
  local = false,
  controls,
}: {
  settings: Settings;
  change: (next: Settings) => void;
  local?: boolean;
  controls?: React.ReactNode;
}) {
  const customized = fields.some(
    ([key]) => settings[key] !== profiles[settings.profile][key],
  );
  return (
    <div className="profilePicker">
      <div className="profileHeading row">
        <h2>Scan profile</h2>
        {customized && (
          <small>
            Custom limits · Select a profile to restore its defaults
          </small>
        )}
        {controls}
      </div>
      <div className="profiles" role="group" aria-label="Scan profile">
        {(Object.keys(profiles) as Profile[]).map((key, index) => {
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
              <Layers depth={index + 1} />
              <span>
                <strong>{profileNames[key]}</strong>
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
              </span>
            </button>
          );
        })}
      </div>
      <small>
        Up to {entryLimit(settings).toLocaleString()} files and folders
        combined.
        {!local &&
          " " +
            settings.downloadSeconds +
            "s download · " +
            settings.seconds +
            "s analysis."}
        {settings.profile !== "standard" &&
          " Larger scans can use more memory and temporary disk space."}
      </small>
      {settings.excludeGenerated && (
        <small>Build and dependency folders are excluded.</small>
      )}
    </div>
  );
}
