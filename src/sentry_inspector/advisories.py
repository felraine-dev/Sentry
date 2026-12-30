"""Separate, explicitly approved enrichment of a completed offline report."""
from .filesystem import Rejected
from .rules import BY_ID


def _candidates(report):
    """Index only validated coordinates. No path, manifest or spec crosses into lookup."""
    candidates = {}
    if not report["dependencies"]:
        return candidates
    from . import osv
    for row in report["dependencies"]:
        if row["status"] != "unchecked":
            continue
        try:
            coord = osv.Coordinate(row["ecosystem"], row["name"], row["version"])
        except ValueError:
            continue
        candidates.setdefault(coord, []).append(row)
    return candidates


def preview(report):
    return sorted(coord.label() for coord in _candidates(report))


def check_advisories(report, labels):
    """Validate every selection before making any request. Mutate a fresh scan once."""
    from . import osv
    if "osv" in report or not labels or len(labels) > osv.MAX_COORDINATES:
        raise Rejected("invalid_osv_selection")
    candidates = _candidates(report)
    index = {c.label(): c for c in candidates}
    if any(label not in index for label in labels):
        raise Rejected("osv_selection_not_in_preview")
    selected = list(dict.fromkeys(index[label] for label in labels))
    results = {}
    omitted = 0
    for coord, ids in osv.lookup(selected).items():
        label = coord.label()
        if ids is None:
            status = "lookup_failed"
            results[label] = {"status": status}
            report["status"] = "partial"
        else:
            status = "matched" if ids else "no_known_match"
            results[label] = {"status": status, "ids": list(ids)}
        paths = set()
        for row in candidates[coord]:
            row.update(status=status, osv_key=label)
            if not ids or row["path"] in paths:
                continue
            paths.add(row["path"])
            findings = report["findings"]
            if len(findings) >= report["limits"]["max_findings"]:
                omitted += 1
                report["status"] = "partial"
                continue
            # Keep the full list once per coordinate, even for a large lockfile.
            refs = [f"https://osv.dev/vulnerability/{identifier}" for identifier in ids[:3]]
            evidence = f"{label} matched {len(ids)} OSV advisory IDs"
            findings.append(BY_ID["OSV001"].finding(
                len(findings) + 1, row["path"], None, evidence, source="osv.dev", references=refs))
    report["osv"] = {"results": results, "omitted_findings": omitted}
