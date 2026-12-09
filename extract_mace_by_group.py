"""Count first recorded cardiovascular outcomes by disease group inside the TRE.

Place beside extract_mace_expanded.py. Uses its extraction and follow-up helpers,
not its main() or its default code-list path. Requires pandas >= 2 and openpyxl.
"""
import argparse
import importlib.util
import logging
from pathlib import Path

import pandas as pd

GROUPS = ["MI", "stroke", "HF", "TIA", "VA", "cardiac_arrest", "implant",
          "operation", "acute_IHD", "cardiomyopathy", "VA_procedure",
          "resuscitation", "CV_death"]


def disease_group(row):
    """Split mixed categories in the supplied code lists; keep procedures separate."""
    code, category = row.Code, row.Category
    if row.Data_source == "ONS":
        return "CV_death"
    if row.System == "OPCS-4":
        if category in ("CABG", "PCI"):
            return "operation"
        if category.startswith("Device:"):
            return "implant"
        if category == "VA procedure":
            return "VA_procedure"
        if category == "Resuscitation":
            return "resuscitation"
    if row.System == "ICD-10":
        if code.startswith(("I21", "I22", "I23")):
            return "MI"
        if code.startswith(("I60", "I61", "I63", "I64")):
            return "stroke"
        if category == "Heart failure":
            return "HF"
        if code.startswith("G45"):
            return "TIA"
        if code.startswith("I46"):
            return "cardiac_arrest"
        if code in ("I470", "I472", "I490"):
            return "VA"
        if code in ("I200", "I240", "I248", "I249"):
            return "acute_IHD"
        if code in ("I255", "I420", "I429"):
            return "cardiomyopathy"
        if code.startswith("I48"):
            return "AF"
    return "other"


def load_engine(path):
    spec = importlib.util.spec_from_file_location("mace_engine", path)
    engine = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(engine)
    return engine


def read_rules(path, engine):
    rules = pd.read_csv(path, dtype="string", keep_default_na=False)
    rules = rules.apply(lambda col: col.str.strip())
    rules["Code"] = engine.normalise_codes(rules["Code"])
    rules["group"] = rules.apply(disease_group, axis=1)
    selected = rules.MACE.isin(["Main", "Sensitivity"])
    if rules.loc[selected, "group"].eq("other").any():
        raise ValueError("Unclassified MACE rules:\n" + rules.loc[selected & rules.group.eq("other")].to_string())
    if not rules.Match_type.isin(["Exact", "Prefix"]).all():
        raise ValueError("Unexpected Match_type")
    return rules


def configure(engine, rules):
    # The existing engine enables ICD-10 prefix matching for names starting MACE.
    outcomes = {"MACE": "MACE", "MACE_sens": "MACE"}
    for group in GROUPS:
        field = "group_" + group
        rules[field] = rules.MACE.where(rules.group.eq(group), "No")
        outcomes[f"MACE_{group}"] = field
        outcomes[f"MACE_{group}_sens"] = field
    # AF is exploratory and deliberately not part of either composite.
    rules["group_AF"] = "No"
    rules.loc[rules.group.eq("AF") & rules.Data_source.eq("HES"), "group_AF"] = "Main"
    outcomes["MACE_AF"] = "group_AF"
    engine.HES_OUTCOMES = outcomes
    engine.OUTCOMES = (*outcomes, "ACM")
    engine.PAIRS = (("MACE", "MACE_sens"),)
    return rules


def summarise(out, rules, output):
    rows = []
    for tier, suffix in [("Main", ""), ("Main+Sensitivity", "_sens")]:
        composite = "MACE" + suffix
        tiers = ["Main"] if not suffix else ["Main", "Sensitivity"]
        active = [g for g in GROUPS if (rules.group.eq(g) & rules.MACE.isin(tiers)).any()]
        eligible = out[f"{composite}_eligible"].eq(1).fillna(False)
        composite_event = out[f"{composite}_event"].eq(1).fillna(False)
        hits = pd.DataFrame({g: out[f"MACE_{g}{suffix}_event"].eq(1).fillna(False)
                             for g in active}, index=out.index).loc[eligible].astype(int)
        # Fixed common risk set: a participant may have several different outcomes.
        assert hits.any(axis=1).equals(composite_event.loc[eligible].astype(bool)), "Group union differs from composite"
        overlap = hits.T @ hits
        overlap.to_csv(output / f"overlap{'_sens' if suffix else '_main'}.csv")
        hits.sum(axis=1).value_counts().sort_index().rename_axis("number_of_groups").rename(
            "participants").to_csv(output / f"group_multiplicity{'_sens' if suffix else '_main'}.csv")
        first_dates = pd.DataFrame({g: out[f"MACE_{g}{suffix}_event_date"] for g in active}).loc[eligible]
        first = first_dates.eq(out.loc[eligible, f"{composite}_event_date"], axis=0) & hits.astype(bool)
        for group in ["composite", *GROUPS]:
            name = composite if group == "composite" else f"MACE_{group}{suffix}"
            enabled = group == "composite" or group in active
            if not enabled:
                rows.append(dict(tier=tier, group=group, active=False))
                continue
            event = out[f"{name}_event"]
            row = dict(tier=tier, group=group, active=True,
                       eligible=int(event.notna().sum()),
                       prevalent=int(out[f"{name}_prevalent"].sum()),
                       events=int(event.sum()), censored=int(event.eq(0).sum()),
                       median_fu_days=out[f"{name}_fu_days"].median(),
                       common_eligible=int(eligible.sum()))
            for source in ("APC", "OP", "ONS"):
                row[f"first_event_{source}"] = int(out[f"{name}_event_source"].eq(source).sum())
            if group == "composite":
                row["events_common_cohort"] = int(composite_event.sum())
            else:
                row.update(events_common_cohort=int(hits[group].sum()),
                           unique_group_events=int((hits[group].eq(1) & hits.sum(axis=1).eq(1)).sum()),
                           first_composite_events=int(first[group].sum()),
                           sole_first_composite_events=int((first[group] & first.sum(axis=1).eq(1)).sum()))
            rows.append(row)
    event = out.MACE_AF_event
    rows.append(dict(tier="Exploratory", group="AF", active=True,
                     eligible=int(event.notna().sum()), prevalent=int(out.MACE_AF_prevalent.sum()),
                     events=int(event.sum()), censored=int(event.eq(0).sum()),
                     median_fu_days=out.MACE_AF_fu_days.median(),
                     first_event_APC=int(out.MACE_AF_event_source.eq("APC").sum()),
                     first_event_OP=int(out.MACE_AF_event_source.eq("OP").sum()), first_event_ONS=0))
    summary = pd.DataFrame(rows)
    summary.to_csv(output / "disease_group_summary.csv", index=False)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, default=Path(__file__).with_name("extract_mace_expanded.py"))
    parser.add_argument("--code-list", type=Path, default=Path("/project/Full_Data/CodesFollowUp_011226.csv"))
    parser.add_argument("--old-code-list", type=Path, default=Path("/project/Full_Data/CodesFollowUp_30112026.csv"))
    parser.add_argument("--output", type=Path, default=Path("/project/DerivedData/mace_by_group"))
    parser.add_argument("--mortality-end", type=pd.Timestamp, help="Verified inclusive cutoff; otherwise use engine default")
    parser.add_argument("--linkage-id-column", default="STUDY_ID")
    parser.add_argument("--new-only", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    engine = load_engine(args.engine)
    if args.mortality_end is not None:
        engine.SOURCE_END["ONS"] = args.mortality_end
    logging.info("Source cutoffs: %s", engine.SOURCE_END)
    cohort = engine.actiheart_baselines(engine.load_linkage_roster(engine.LINKED_ROSTER, args.linkage_id_column))
    cohort_ids = cohort.STUDY_ID.dropna()
    versions = [("011226", args.code_list)]
    if not args.new_only:
        versions.insert(0, ("301126", args.old_code_list))
    summaries = []
    for version, path in versions:
        output = args.output / version
        output.mkdir(parents=True, exist_ok=True)
        rules = configure(engine, read_rules(path, engine))
        rules.to_csv(output / "grouped_code_rules.csv", index=False)
        hes = rules[rules.Data_source.eq("HES")]
        ons = rules[rules.Data_source.eq("ONS") & rules.System.eq("ICD-10")]
        parts = engine.extract_hes_events(engine.APC, "APC", cohort_ids, hes)
        parts.extend(engine.extract_hes_events(engine.OP, "OP", cohort_ids, hes))
        death, fatal = engine.extract_deaths(cohort_ids, ons)
        events = pd.concat([*parts, *fatal], ignore_index=True)[engine.EVENT_COLUMNS].drop_duplicates()
        events["within_source_coverage"] = events.event_date.le(events.source.map(engine.SOURCE_END))
        out = engine.build_followup(cohort, events, death)
        summary = summarise(out, rules, output)
        summaries.append(summary.assign(version=version))
        # Participant-level outputs and dates must remain inside the TRE.
        out.to_csv(output / "outcomes.csv")
        events.to_csv(output / "matched_events.csv", index=False)
        logging.info("%s results:\n%s", version, summary.to_string(index=False))
    combined = pd.concat(summaries, ignore_index=True)
    combined.to_csv(args.output / "all_group_summaries.csv", index=False)
    if len(summaries) == 2:
        old, new = (s.set_index(["tier", "group"]) for s in summaries)
        fields = ["eligible", "prevalent", "events", "events_common_cohort", "unique_group_events"]
        comparison = old[fields].add_suffix("_old").join(new[fields].add_suffix("_new"), how="outer")
        # Inactive groups have no risk set, so only their event count is zero by definition.
        comparison["events_change"] = comparison.events_new.fillna(0) - comparison.events_old.fillna(0)
        comparison.to_csv(args.output / "version_comparison.csv")


if __name__ == "__main__":
    main()
