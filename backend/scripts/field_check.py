"""Aggregate consented exports from docs/field-check.html without network access."""
import argparse
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
import json
import math
from pathlib import Path
import re
from uuid import UUID

IST = timezone(timedelta(hours=5, minutes=30))
ROUNDS = {"quiet", "noise", "offline"}


def require(condition):
    if not condition:
        raise ValueError("Incomplete or inconsistent field record")


def code(value):
    return isinstance(value, str) and bool(re.fullmatch("[A-Z0-9]{6,12}", value))


def stamp(value):
    require(isinstance(value, str) and value.endswith("Z"))
    return datetime.fromisoformat(value[:-1] + "+00:00")


def amount(value, minimum=0):
    return type(value) is int and minimum <= value <= 10**12


def valid_version(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[a-zA-Z0-9._-]{1,40}", value))


def earnings(before, after):
    """Match pre-registered plot seasons. All monetary inputs are integer paise."""
    f = before["forecast"]
    require(f["kind"] == "agry.forecast.v1" and valid_version(f["version"]))
    require(isinstance(f["id"], str) and str(UUID(f["id"])) == f["id"] and UUID(f["id"]).version == 4)
    require(before["enrolled"] is True and after["independent"] is True and after["receipts"] is True)
    require(code(before["observer"]) and code(after["reviewer"]) and code(after["evidence"]))
    require(before["observer"] != after["reviewer"])
    saved, registered, checked = stamp(f["saved_utc"]), stamp(before["at"]), stamp(after["at"])
    harvest = date.fromisoformat(after["harvest"])
    require(saved <= registered and registered - saved <= timedelta(days=1))
    require(registered.astimezone(IST).date() < harvest <= checked.astimezone(IST).date())
    require(f["basis"] in ("A2", "A2+FL", "C2") and f["basis"] == after["basis"])
    require(re.fullmatch("[a-zA-Z0-9_-]{1,60}", f["crop"]) and f["crop"] == after["crop"])
    for acres in (f["acres"], after["acres"]):
        require(type(acres) in (float, int) and math.isfinite(acres) and acres > 0)
    require(math.isclose(f["acres"], after["acres"], rel_tol=0, abs_tol=0.000001))
    require(amount(f["cost_paise"], 1) and amount(f["net_paise"], -f["cost_paise"]))
    require(amount(after["gross"]) and amount(after["production"], 1) and amount(after["selling"]))
    actual = after["gross"] - after["production"] - after["selling"]
    return f["net_paise"], actual


def trial(row):
    require(row["condition"] in ROUNDS and valid_version(row["version"]))
    require(re.fullmatch("[a-z]{2,3}", row["language"]) and re.fullmatch("[A-Z][0-9]{2}", row["dialect"]))
    tasks = row["tasks"]
    require(len(tasks) == 3 and {x["task"] for x in tasks} == {"crop", "buyers", "price"})
    for task in tasks:
        require(task["outcome"] in ("unassisted", "assisted", "failed", "unsafe"))
        require(amount(task["seconds"], 1) and amount(task["turns"]) and task["turns"] <= 999)
        require(amount(task["correct"]) and task["correct"] <= task["turns"])


def summarize(records, now=None):
    now = now or datetime.now(timezone.utc)
    pairs, observations = defaultdict(list), defaultdict(list)
    forecasts, packets = Counter(), Counter()
    excluded = Counter()
    for r in records:
        try:
            require(isinstance(r, dict) and r["consent"] is True and code(r["code"]) and stamp(r["at"]) <= now)
            if r["kind"] == "trial":
                trial(r)
                observations[r["code"], r["version"], r["condition"]].append(r)
            elif r["kind"] in ("before", "after"):
                if r["kind"] == "before":
                    forecasts[r["forecast"]["id"]] += 1
                else:
                    packets[r["evidence"]] += 1
                pairs[r["code"]].append(r)
            else:
                raise ValueError()
        except (KeyError, TypeError, ValueError, OverflowError):
            excluded["invalid_files"] += 1

    errors = []
    for rows in pairs.values():
        forms = {r["kind"]: r for r in rows}
        if len(rows) != 2 or len(forms) != 2:
            excluded["unmatched_or_duplicate_seasons"] += 1
            continue
        before, after = forms["before"], forms["after"]
        if forecasts[before["forecast"]["id"]] != 1 or packets[after["evidence"]] != 1:
            excluded["reused_estimate_or_evidence"] += 1
            continue
        try:
            errors.append(earnings(before, after))
        except (KeyError, TypeError, ValueError, OverflowError):
            excluded["incomparable_or_unverified_seasons"] += 1
    n = len(errors)
    totals = defaultdict(Counter)
    rounds = defaultdict(set)
    for (person, version, condition), entries in observations.items():
        if len(entries) != 1:
            excluded["duplicate_trial_rounds"] += 1
            continue
        row = entries[0]
        group = (version, row["language"], row["dialect"])
        rounds[(person, *group)].add(condition)
        counts = totals["/".join((*group, condition))]
        counts["sessions"] += 1
        for task in row["tasks"]:
            counts[task["outcome"]] += 1
            counts["seconds"] += task["seconds"]
            counts["speech_attempts"] += task["turns"]
            counts["correct"] += task["correct"]
    for counts in totals.values():
        attempts = counts["speech_attempts"]
        counts["speech_success_fraction"] = round(counts["correct"] / attempts, 4) if attempts else None
        counts["unassisted_fraction"] = round(counts["unassisted"] / (3 * counts["sessions"]), 4)
    return {
        "reviewed_plot_seasons": n,
        "mean_actual_net_inr": round(sum(a for p, a in errors) / (100*n), 2) if n else None,
        "mean_absolute_error_inr": round(sum(abs(p-a) for p, a in errors) / (100*n), 2) if n else None,
        "mean_forecast_minus_actual_inr": round(sum(p-a for p, a in errors) / (100*n), 2) if n else None,
        "predicted_nonloss_actual_loss": sum(p >= 0 > a for p, a in errors),
        "participant_versions_with_all_three_rounds": sum(s == ROUNDS for s in rounds.values()),
        "trials_by_build_language_group_condition": dict(totals),
        "excluded": dict(excluded),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    if not args.folder.is_dir():
        parser.error("Supply a directory of field record JSON files.")
    records = []
    for path in args.folder.glob("*.json"):
        try:
            require(path.stat().st_size < 65536)
            records.append(json.loads(path.read_text(encoding="utf-8")))
        except (ValueError, OSError, RecursionError):
            records.append(None)
    print(json.dumps(summarize(records), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
