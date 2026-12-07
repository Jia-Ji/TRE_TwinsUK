"""Compare original and cumulative expanded MACE definitions inside the TwinsUK TRE."""
import logging
import re
from pathlib import Path

import pandas as pd

log = logging.getLogger(__name__)

PROJECT = Path("/project")
FULL_DATA = PROJECT / "Full_Data"
APC = FULL_DATA / "Admitted_Patient_Care_Data_(HES_APC)_V3.csv"
OP = FULL_DATA / "Outpatient_Care_Data_(HES_OP)_V3.csv"
MORTALITY = FULL_DATA / "Mortality_Data_V3.csv"
CODE_LIST = FULL_DATA / "CodesFollowUp_30112026.csv"
OUTPUT = PROJECT / "DerivedData" / "incremental_mace"
ACTIHEART_RELEASE = PROJECT / "Internal_Data/I1334_29.08.2025"
ACTIHEART = ACTIHEART_RELEASE / "Actiheart_Study_GPR_Processed_Files"
ACTIHEART_SUMMARY = ACTIHEART_RELEASE / "DS00016_Actiheart/Actiheart_Data.xlsx"
BASELINE_SOURCE = "summary"  # Use workbook dates with raw fallback, or "raw" for all dates.
SUMMARY_SHEET, SUMMARY_ID, SUMMARY_DATE = "Sheet1", "id", "startdate"
# This workbook stores calendar dates. Use "1960-01-01" only for a verified
# export containing numeric days since the Stata date origin.
SUMMARY_DATE_ORIGIN = None
TIME_COLUMN, EPOCH_COLUMN = "Real_Time", "timepoint"

# This release was previously reported to share IDs across sources. Configure a
# crosswalk if the TRE uses separate Actiheart and EHR pseudonyms.
LINKING_FILE = None
LINKING_ACTIHEART_ID, LINKING_STUDY_ID = "id", "STUDY_ID"
LINKED_ROSTER = PROJECT / "Resources" / "Successful_Linkage_Cohort_V3.csv"
ROSTER_FLAG = "linkage_2025"
ROSTER_START = {"APC": None, "OP": None, "ONS": None}
ROSTER_END = {"APC": None, "OP": None, "ONS": None}

APC_SPELL_ID = "SUSSPELLID"  # Set to a verified equivalent header if needed.
# Optional verified provider/admission-date fallback. Shared keys with more than
# one episode numbered 1 are ambiguous and are discarded.
APC_FALLBACK_PROVIDER = None
EMERGENCY_METHODS = {"21", "22", "23", "24", "25", "28", "2A", "2B", "2D"}

HES_APC_END = pd.Timestamp("2025-03-31")  # Linkage Data User Guide v1.0, researcher supplied.
HES_OP_END = pd.Timestamp("2025-03-31")  # Same source.
MORTALITY_END = pd.Timestamp("2026-06-10")  # Researcher-supplied maximum observed death date.
COMPOSITE_END = min(HES_APC_END, HES_OP_END, MORTALITY_END)
SOURCE_END = {"APC": HES_APC_END, "OP": HES_OP_END, "ONS": MORTALITY_END}
HES_OUTCOMES = {"MACE": "MACE", "MACE_sens": "MACE",
                "CVD": "Broad_CVD", "CVD_sens": "Broad_CVD"}
# Each stage adds to the preceding stage. Original outcomes remain unchanged.
# Prefixes are restricted to valid ICD-10 categories; OPCS codes stay exact.
STAGES = {
    "MACE_01_prefix": ("I21 I22 I50 I61 I63 I64", "", ""),
    "MACE_02_mi_complications": ("I23", "", ""),
    "MACE_03_stroke": ("I60", "I636", ""),
    "MACE_04_tia": ("", "G450 G451 G452 G453 G458 G459", ""),
    "MACE_05_unstable_angina": ("", "I200", ""),
    "MACE_06_revascularisation": ("", "", "REVASC"),
    "MACE_07_implants": ("", "", "K591 K592 K596 K721 K607 K617"),
    "MACE_08_ventricular_ablation": ("", "", "K576 K641"),
    "MACE_09_resuscitation": ("", "", "X503 X504"),
    "MACE_10_cardiomyopathy": ("", "I255 I420 I429", ""),
    "MACE_11_other_acute_ihd": ("", "I240 I248 I249", ""),
    "MACE_12_sudden_death": ("", "", ""),
}
HES_OUTCOMES.update({name: "MACE" for name in STAGES})
OUTCOMES = (*HES_OUTCOMES, "CVM", "CVM_sens", "ACM")
PAIRS = (("MACE", "MACE_sens"), ("CVD", "CVD_sens"), ("CVM", "CVM_sens"))
EVENT_COLUMNS = ["STUDY_ID", "event_date", "outcome", "source", "code", "system", "history_only"]


def ids(values):
    return values.astype("string").str.strip().replace("", pd.NA).str.replace(
        r"^0+(?=\d+$)", "", regex=True
    )


def dates(values):
    text = values.astype("string").str.strip()
    iso = text.str.match(r"\d{4}-\d{2}-\d{2}", na=False)
    parsed = pd.to_datetime(text.where(~iso), dayfirst=True, format="mixed", errors="coerce")
    parsed = parsed.fillna(pd.to_datetime(text.where(iso), format="ISO8601", errors="coerce"))
    return parsed.mask(parsed.dt.normalize().isin(pd.to_datetime(["1800-01-01", "1801-01-01"])))


def raw_baselines(recordings):
    rows = []
    for number, (path, participant_id) in enumerate(recordings, 1):
        reader = {".csv": pd.read_csv, ".xlsx": pd.read_excel}[path.suffix.lower()]
        raw = reader(path, usecols=[TIME_COLUMN, EPOCH_COLUMN])
        epochs = dates(raw.loc[pd.to_numeric(raw[EPOCH_COLUMN], errors="coerce").ge(0), TIME_COLUMN])
        rows.append((participant_id, epochs.min(), epochs.nunique()))
        if number % 50 == 0 or number == len(recordings):
            log.info("Actiheart: processed %d/%d recordings", number, len(recordings))
    selected = pd.DataFrame(rows, columns=["actiheart_id", "baseline_date", "usable_epochs"]).sort_values(
        ["usable_epochs", "baseline_date"], ascending=[False, True]
    )
    return selected.drop_duplicates("actiheart_id").set_index("actiheart_id")["baseline_date"]


def load_linkage_roster(path):
    log.info("Reading linkage roster %s", path)
    roster = pd.read_csv(path, dtype="string")
    roster.columns = roster.columns.str.strip().str.lower()
    id_column = "study_id"
    missing = {id_column, ROSTER_FLAG} - set(roster.columns)
    if missing:
        raise ValueError(f"{path.name} is missing columns: {', '.join(sorted(missing))}")
    roster["STUDY_ID"] = ids(roster[id_column])
    roster = roster.dropna(subset=["STUDY_ID"]).set_index("STUDY_ID", verify_integrity=True)
    raw_flag = roster[ROSTER_FLAG].str.strip().str.lower().replace("", pd.NA)
    flags = raw_flag.map({"1": True, "true": True, "yes": True,
                          "0": False, "false": False, "no": False})
    if (raw_flag.notna() & flags.isna()).any():
        raise ValueError(f"{path.name} contains unrecognised {ROSTER_FLAG} values")
    roster[ROSTER_FLAG] = flags.astype("boolean")
    return roster


def log_unconfirmed_linkage(study_ids, in_roster, linked):
    reasons = {
        "linkage_2025 is FALSE": linked.eq(False).fillna(False) & in_roster,
        "STUDY_ID absent from roster": study_ids.notna() & ~in_roster,
        "linkage_2025 is blank": in_roster & linked.isna(),
        "Actiheart ID has no STUDY_ID mapping": study_ids.isna(),
    }
    for reason, mask in reasons.items():
        participants = study_ids[mask]
        if participants.empty:
            continue
        log.warning("Actiheart linkage audit: %d participants; %s", len(participants), reason)
        for actiheart_id, study_id in participants.items():
            log.warning("Actiheart linkage audit: actiheart_id=%s, STUDY_ID=%s, reason=%s",
                        actiheart_id, study_id if pd.notna(study_id) else "missing", reason)


def actiheart_baselines(roster):
    paths = sorted(path for path in ACTIHEART.iterdir() if path.is_file()
                   and re.search(r"_GPRProcessedFL(?:Data|Dtata)$", path.stem, re.I))
    if not paths:
        raise ValueError(f"No processed Actiheart recordings found in {ACTIHEART}")
    prefixes = [path.name.partition("_")[0] for path in paths]
    for path, prefix in zip(paths, prefixes):
        if not prefix.isdecimal():
            raise ValueError(f"Expected numeric ID before the first underscore in {path.name}")
    raw_ids = ids(pd.Series(prefixes, dtype="string"))
    cohort = pd.DataFrame(index=pd.Index(raw_ids.drop_duplicates(), name="actiheart_id"))

    log.info("Checking raw filename IDs against %s [%s]", ACTIHEART_SUMMARY, SUMMARY_SHEET)
    summary = pd.read_excel(ACTIHEART_SUMMARY, sheet_name=SUMMARY_SHEET,
                            usecols=[SUMMARY_ID, SUMMARY_DATE] if BASELINE_SOURCE == "summary" else [SUMMARY_ID],
                            dtype={SUMMARY_ID: "string"})
    summary_ids = ids(summary[SUMMARY_ID])
    raw_set, summary_set = set(cohort.index), set(summary_ids.dropna())
    log.info("Actiheart ID check: %d raw filenames (%d distinct IDs), "
             "%d summary rows (%d distinct IDs, %d rows without IDs)",
             len(paths), len(raw_set), len(summary), len(summary_set), summary_ids.isna().sum())
    for label, difference in (("Raw filenames only", raw_set - summary_set),
                              (f"{ACTIHEART_SUMMARY.name} only", summary_set - raw_set)):
        if difference:
            log.warning("%s (%d): %s", label, len(difference), ", ".join(sorted(difference, key=lambda x: (len(x), x))))
    if raw_set == summary_set:
        log.info("Raw filename and workbook ID sets match")

    if BASELINE_SOURCE == "summary":
        raw_date = summary[SUMMARY_DATE]
        text = raw_date.astype("string").str.strip()
        numeric = text.str.fullmatch(r"-?\d{1,5}(?:\.0+)?", na=False)
        summary_dates = dates(text.where(~numeric))
        if numeric.any() and SUMMARY_DATE_ORIGIN is not None:
            elapsed = pd.to_numeric(text[numeric]).astype("int64")
            summary_dates.loc[numeric] = pd.to_datetime(
                elapsed, unit="D", origin=SUMMARY_DATE_ORIGIN, errors="coerce"
            )
        elif numeric.any():
            log.warning("Ignoring %d numeric workbook dates because no date origin is configured",
                        numeric.sum())
        earliest = summary_dates.groupby(summary_ids).min()
        cohort["baseline_date"] = earliest.reindex(cohort.index)
    elif BASELINE_SOURCE == "raw":
        cohort["baseline_date"] = pd.NaT
    else:
        raise ValueError("BASELINE_SOURCE must be 'summary' or 'raw'")
    cohort["baseline_source"] = pd.Series("summary", index=cohort.index, dtype="string").where(
        cohort["baseline_date"].notna()
    )
    needs_raw = set(cohort.index[cohort["baseline_date"].isna()])
    if needs_raw:
        log.info("Reading raw baseline dates for %d participants using the largest-recording rule", len(needs_raw))
        recordings = [(path, participant_id) for path, participant_id in zip(paths, raw_ids)
                      if participant_id in needs_raw]
        cohort["baseline_date"] = cohort["baseline_date"].fillna(raw_baselines(recordings))
        cohort.loc[cohort["baseline_source"].isna() & cohort["baseline_date"].notna(),
                   "baseline_source"] = "raw"
    cohort["baseline_date"] = cohort["baseline_date"].dt.normalize()
    if LINKING_FILE is None:
        cohort["STUDY_ID"] = cohort.index
    else:
        links = pd.read_csv(LINKING_FILE, dtype="string", usecols=[LINKING_ACTIHEART_ID, LINKING_STUDY_ID])
        links = links.apply(ids).dropna().drop_duplicates()
        if links[LINKING_ACTIHEART_ID].duplicated().any() or links[LINKING_STUDY_ID].duplicated().any():
            raise ValueError("Expected a one-to-one Actiheart to STUDY_ID crosswalk")
        cohort["STUDY_ID"] = links.set_index(LINKING_ACTIHEART_ID)[LINKING_STUDY_ID].reindex(cohort.index)

    study_ids = cohort["STUDY_ID"]
    in_roster = study_ids.isin(roster.index)
    # This roster supplies a single release-wide flag for APC, OP and ONS.
    linked = study_ids.map(roster[ROSTER_FLAG]).where(in_roster, False).where(study_ids.notna())
    log_unconfirmed_linkage(study_ids, in_roster, linked)
    if study_ids.notna().any() and not in_roster.any():
        raise ValueError("No Actiheart STUDY_IDs match the linkage roster. Check the ID namespace and crosswalk.")
    log.info("%s roster: %d/%d mapped Actiheart IDs found",
             ROSTER_FLAG, in_roster.sum(), study_ids.notna().sum())
    cohort["linkage_assumed"] = False
    for source in SOURCE_END:
        cohort[f"{source}_linked"] = linked
        for label, columns in (("start", ROSTER_START), ("end", ROSTER_END)):
            field = columns[source]
            cohort[f"{source}_linkage_{label}"] = (
                dates(cohort["STUDY_ID"].map(roster[field])).dt.normalize()
                if field else pd.NaT
            )
    return cohort


def normalise_codes(values):
    return values.str.strip().str.upper().str.replace(".", "", regex=False)


def load_codes():
    rules = pd.read_csv(CODE_LIST, dtype="string", keep_default_na=False)
    rules = rules.apply(lambda column: column.str.strip())
    rules["Code"] = normalise_codes(rules["Code"])
    hes = rules[rules["Data_source"].eq("HES")]
    ons = rules[rules["Data_source"].eq("ONS") & rules["System"].eq("ICD-10")]
    actual = (len(hes), len(ons))
    if actual != (284, 3):
        log.warning("Code-list row counts HES/ONS: %s; expected (284, 3)", actual)
    if not hes["Match_type"].eq("Exact").all() or not ons["Match_type"].isin(["Exact", "Prefix"]).all():
        raise ValueError("Unexpected HES/ONS match types in the code list")
    expected = ((40, 0), (60, 58), (126, 101), (157, 120))
    for (outcome, field), counts in zip(list(HES_OUTCOMES.items())[:4], expected):
        selected = hes[hes[field].isin(tiers(outcome))]
        found = tuple(selected.loc[selected["System"].eq(kind), "Code"].nunique()
                      for kind in ("ICD-10", "OPCS-4"))
        log.info("%s HES rules (ICD-10/OPCS-4): %s", outcome, found)
        if found != counts:
            log.warning("%s expected HES rule counts %s; using the supplied file", outcome, counts)
    return hes, ons


def tiers(outcome):
    return ["Main", "Sensitivity"] if outcome.endswith("_sens") or outcome == "MACE_12_sudden_death" else ["Main"]


def hes_fields(headers, stem):
    """Choose one code field per position, preferring its four-character version."""
    fields = {}
    for column in headers:
        match = re.fullmatch(stem + r"_(4_)?(\d+)", column)
        if match:
            slot = int(match[2])
            if match[1] or slot not in fields:
                fields[slot] = column
    return fields


def spell_keys(data, admission):
    spell = data.get(APC_SPELL_ID.upper(), pd.Series(pd.NA, index=data.index, dtype="string"))
    spell = spell.str.strip().replace({"": pd.NA, "-": pd.NA, "0": pd.NA})
    key = data["STUDY_ID"] + "|spell|" + spell
    if APC_FALLBACK_PROVIDER:
        provider = data[APC_FALLBACK_PROVIDER.upper()].str.strip().replace({"": pd.NA, "-": pd.NA})
        fallback = data["STUDY_ID"] + "|admission|" + provider + "|" + admission.dt.strftime("%Y-%m-%d").astype("string")
        first_episodes = pd.to_numeric(data["EPIORDER"], errors="coerce").eq(1)
        one_admission = fallback[first_episodes].value_counts().loc[lambda count: count.eq(1)].index
        # Only form fallback keys for groups wholly missing the official key.
        mixed = fallback[spell.notna()].dropna()
        key = key.fillna(fallback.where(fallback.isin(one_admission) & ~fallback.isin(mixed)))
    return key


def extract_hes_events(path, source, cohort_ids, rules):
    headers = pd.read_csv(path, nrows=0).columns
    upper = {name.upper(): name for name in headers}
    diagnosis = hes_fields(upper, "DIAG")
    procedure = hes_fields(upper, "OPERTN")
    if not diagnosis or not procedure:
        missing = [name for name, fields in (("DIAG", diagnosis), ("OPERTN", procedure)) if not fields]
        raise ValueError(f"{source}: required numbered field families missing: {', '.join(missing)}")
    op_dates = {int(match[1]): name for name in upper if (match := re.fullmatch(r"OPDATE_(\d+)", name))}
    is_apc = source == "APC"
    required = {"STUDY_ID", "ADMIMETH"} if is_apc else {"STUDY_ID", "APPTDATE", "ATTENDED"}
    if is_apc and APC_FALLBACK_PROVIDER:
        required.update({APC_FALLBACK_PROVIDER.upper(), "ADMIDATE", "EPIORDER"})
    if required - upper.keys() or (is_apc and not ({"EPISTART", "ADMIDATE"} & upper.keys())):
        raise ValueError(f"{source}: check required headers {sorted(required)} and episode/admission dates")
    useful = {*required, *diagnosis.values(), *procedure.values()}
    useful.update(name for name in upper if re.fullmatch(r"DIAG_\d+", name))
    if is_apc:
        useful.update({"EPISTART", "ADMIDATE", APC_SPELL_ID.upper(), *op_dates.values()})
    log.info("%s: reading %s (%d diagnosis, %d procedure positions)", source, path, len(diagnosis), len(procedure))
    chunks, rows_read = [], 0
    for chunk in pd.read_csv(path, usecols=lambda name: name.upper() in useful, dtype="string", chunksize=50000):
        rows_read += len(chunk)
        chunk.columns = chunk.columns.str.upper()
        chunk["STUDY_ID"] = ids(chunk["STUDY_ID"])
        chunks.append(chunk[chunk["STUDY_ID"].isin(cohort_ids)])
        log.info("%s: read %d rows", source, rows_read)
    if not chunks:
        return []
    data = pd.concat(chunks, ignore_index=True)
    if not is_apc:
        attendance = pd.to_numeric(data["ATTENDED"], errors="coerce")
        excluded = attendance.isin([2, 3, 4, 7])
        unknown = ~attendance.isin([2, 3, 4, 5, 6, 7])
        log.info("OP attendance: excluded %d; retained %d recorded 5/6 and %d unknown/other",
                 excluded.sum(), attendance.isin([5, 6]).sum(), unknown.sum())
        data = data.loc[~excluded]

    blank_date = pd.Series(pd.NaT, index=data.index, dtype="datetime64[ns]")
    admission = dates(data["ADMIDATE"]).dt.normalize() if "ADMIDATE" in data else blank_date
    episode = dates(data["EPISTART"]).dt.normalize() if "EPISTART" in data else blank_date
    default_date = episode.fillna(admission) if is_apc else dates(data["APPTDATE"]).dt.normalize()
    raw_codes = data[[*diagnosis.values(), *procedure.values()]].apply(normalise_codes)
    cleaned = raw_codes.apply(lambda column: column.str[:4].where(column.str.len().ge(4)))
    # Prefer the four-character column, but use the three-character field if blank.
    # This fallback is only used for the new stages, never for original outcomes.
    # The additional fields are loaded below when present.
    for slot, column in diagnosis.items():
        short = next((name for name in data if re.fullmatch(r"DIAG_\d+", name) and int(name.split("_")[-1]) == slot), "")
        if short in data and short != column:
            raw_codes[column] = raw_codes[column].replace("", pd.NA).fillna(normalise_codes(data[short]))
    if is_apc:
        spells = spell_keys(data, admission)
        mi_codes = rules.loc[rules["System"].eq("ICD-10") & rules["Category"].eq("MI / coronary")
                             & rules["MACE"].eq("Main"), "Code"]
        contains_mi = cleaned[list(diagnosis.values())].isin(set(mi_codes)).any(axis=1)
        # Admission method may only be populated on one episode of the spell.
        emergency = data["ADMIMETH"].str.strip().str.upper().isin(EMERGENCY_METHODS)
        emergency_spells = spells[emergency].dropna()
        mi_spells = spells[contains_mi].dropna()
        procedure_fallback = spells.isin(emergency_spells) & ~spells.isin(mi_spells)
        if not spells.notna().any():
            log.warning("APC: no usable spell key; MACE sensitivity procedure fallback cannot be established")
    else:
        procedure_fallback = pd.Series(False, index=data.index)

    events = []
    history_codes = set(rules.loc[rules["Note"].str.match(r"History code\b", case=False), "Code"])
    missing_date = episode_fallback = admission_fallback = unknown_spell = 0
    for system, fields in (("ICD-10", diagnosis), ("OPCS-4", procedure)):
        by_system = rules[rules["System"].eq(system)]
        listed = {outcome: set(by_system.loc[by_system[field].isin(tiers(outcome)), "Code"])
                  for outcome, field in HES_OUTCOMES.items()}
        revasc = set(by_system.loc[by_system["Category"].isin(["CABG", "PCI"])
                                  & by_system["MACE"].eq("Sensitivity"), "Code"])
        for slot, column in fields.items():
            codes = cleaned[column]
            op_date = blank_date
            if is_apc and system == "OPCS-4" and slot in op_dates:
                op_date = dates(data[op_dates[slot]]).dt.normalize()
            day = op_date.fillna(default_date)
            any_match = pd.Series(False, index=data.index)
            cumulative = codes.isin(listed["MACE"])
            for outcome, selected in listed.items():
                hit = codes.isin(selected)
                matched_codes = codes
                if outcome in STAGES:
                    prefixes, exact, procedures = STAGES[outcome]
                    if system == "ICD-10":
                        raw = raw_codes[column]
                        valid = raw.str.fullmatch(r"[A-Z]\d{2}[0-9A-Z]?", na=False)
                        additions = raw.isin(exact.split())
                        for prefix in prefixes.split():
                            prefix_hit = raw.str.startswith(prefix, na=False) & valid
                            if prefix == "I63":
                                prefix_hit &= ~raw.eq("I636").fillna(False)
                            additions |= prefix_hit
                        cumulative |= additions
                        matched_codes = raw.where(~codes.isin(listed["MACE"]), codes)
                    else:
                        selected_procedures = revasc if procedures == "REVASC" else set(procedures.split())
                        cumulative |= codes.isin(selected_procedures)
                    hit = cumulative.copy()
                if system == "OPCS-4" and outcome == "MACE_sens":
                    needs_fallback = hit & ~codes.isin(listed["MACE"])
                    if is_apc:
                        unknown_spell += int((needs_fallback & spells.isna()).sum())
                    hit &= ~needs_fallback | procedure_fallback
                any_match |= hit
                keep = hit & day.notna()
                if keep.any():
                    events.append(pd.DataFrame({"STUDY_ID": data.loc[keep, "STUDY_ID"],
                                                "event_date": day[keep], "outcome": outcome,
                                                "source": source, "code": matched_codes[keep], "system": system,
                                                "history_only": matched_codes[keep].isin(history_codes)}))
            missing_date += int((any_match & day.isna()).sum())
            if is_apc:
                if system == "OPCS-4":
                    episode_fallback += int((any_match & op_date.isna() & episode.notna()).sum())
                admission_fallback += int((any_match & op_date.isna() & episode.isna() & admission.notna()).sum())
    log.info("%s: %d cohort rows; matched positions missing date=%d, procedure-to-episode fallbacks=%d, "
             "admission-date fallbacks=%d, possible MACE sensitivity procedures without spell key=%d",
             source, len(data), missing_date, episode_fallback, admission_fallback, unknown_spell)
    return events


def extract_deaths(cohort_ids, rules):
    fields = ["STUDY_ID", "REG_DATE_OF_DEATH", "S_UNDERLYING_COD_ICD10"]
    death = pd.read_csv(MORTALITY, dtype="string", usecols=fields)
    death["death_date"] = dates(death.pop("REG_DATE_OF_DEATH")).dt.normalize()
    observed_end = death["death_date"].max()
    if pd.isna(observed_end) or observed_end != MORTALITY_END:
        log.warning("Entire mortality file maximum valid death date %s differs from configured %s",
                    observed_end, MORTALITY_END.date())
    else:
        log.info("Entire mortality file maximum valid death date agrees with configured %s", MORTALITY_END.date())
    death["STUDY_ID"] = ids(death["STUDY_ID"])
    death = death[death["STUDY_ID"].isin(cohort_ids)].copy()
    cause = normalise_codes(death.pop("S_UNDERLYING_COD_ICD10"))
    death["underlying_cause"] = cause.where(cause.str.fullmatch(r"[A-Z]\d{2}[\dX]?", na=False))
    grouped = death.groupby("STUDY_ID")
    conflicts = grouped[["death_date", "underlying_cause"]].nunique().gt(1)
    out = grouped[["death_date", "underlying_cause"]].first()
    out["death_conflict"] = conflicts.any(axis=1)
    out.loc[conflicts["death_date"], "death_date"] = pd.NaT
    out.loc[conflicts["underlying_cause"], "underlying_cause"] = pd.NA
    out["death_date_missing"] = out["death_date"].isna() & ~conflicts["death_date"]
    log.info("Mortality cohort IDs: %d; conflicting dates=%d, conflicting valid causes=%d, undated=%d",
             len(out), conflicts["death_date"].sum(), conflicts["underlying_cause"].sum(),
             out["death_date_missing"].sum())

    events = []
    for name in OUTCOMES:
        field = HES_OUTCOMES.get(name, "CVM")
        code = out["underlying_cause"]
        hit = out["death_date"].notna() & ~conflicts["death_date"]
        if name != "ACM":
            selected = rules[rules[field].isin(tiers(name))]
            exact = selected.loc[selected["Match_type"].eq("Exact"), "Code"]
            prefixes = selected.loc[selected["Match_type"].eq("Prefix"), "Code"]
            prefix_match = pd.Series(False, index=out.index)
            for prefix in prefixes:
                # Require a valid category (two digits) after a chapter prefix.
                prefix_match |= code.str.match(re.escape(prefix) + r"\d{2}", na=False)
            hit &= ~conflicts["underlying_cause"] & (code.isin(exact) | prefix_match)
        events.append(pd.DataFrame({"STUDY_ID": out.index[hit], "event_date": out.loc[hit, "death_date"],
                                    "outcome": name, "source": "ONS", "code": code[hit],
                                    "system": "ICD-10", "history_only": False}).reset_index(drop=True))
    return out, events


def build_followup(cohort, events, death):
    out = cohort.join(death, on="STUDY_ID")
    out[["death_conflict", "death_date_missing"]] = out[
        ["death_conflict", "death_date_missing"]
    ].astype("boolean").fillna(False)
    baseline, death_date = out["baseline_date"], out["death_date"]
    timed = events.merge(out.reset_index(), on="STUDY_ID", how="inner", validate="many_to_one")
    timed = timed[timed["within_source_coverage"] &
                  (timed["death_date"].isna() | timed["event_date"].le(timed["death_date"]))]
    # Apply available source linkage dates to candidate events and HES history.
    observed = pd.Series(False, index=timed.index)
    for source in SOURCE_END:
        start, end = timed[f"{source}_linkage_start"], timed[f"{source}_linkage_end"]
        observed |= (timed["source"].eq(source) & timed[f"{source}_linked"].fillna(True)
                     & (start.isna() | timed["event_date"].ge(start))
                     & (end.isna() | timed["event_date"].le(end)))
    timed = timed[observed]
    for name in OUTCOMES:
        composite = name in HES_OUTCOMES
        sources = list(SOURCE_END) if composite else ["ONS"]
        cutoff = COMPOSITE_END if composite else MORTALITY_END
        flags = out[[f"{source}_linked" for source in sources]]
        unlinked = flags.eq(False).fillna(False).any(axis=1)
        unknown = flags.isna().any(axis=1)
        starts = out[[f"{source}_linkage_start" for source in sources]]
        start = starts.max(axis=1)
        admin = pd.Series(cutoff, index=out.index)
        end = pd.concat([admin, *[out[f"{source}_linkage_end"] for source in sources]], axis=1).min(axis=1)
        censor = pd.concat([end, death_date], axis=1).min(axis=1)

        candidates = timed[timed["outcome"].eq(name)]
        reason = pd.Series("", index=out.index, dtype="string")
        reason.loc[unknown] = "unknown_linkage"
        reason.loc[unlinked] = "not_linked"
        reason.loc[baseline.isna()] = "missing_baseline"
        reason.loc[reason.eq("") & start.gt(baseline)] = "baseline_before_linkage"
        reason.loc[reason.eq("") & baseline.ge(end)] = "baseline_on_or_after_coverage_end"
        reason.loc[reason.eq("") & death_date.le(baseline)] = "death_on_or_before_baseline"
        reason.loc[reason.eq("") & out["death_date_missing"]] = "missing_death_date"
        # A known date with conflicting causes is handled like unknown cause.
        reason.loc[reason.eq("") & out["death_conflict"] & death_date.isna()] = "conflicting_death_dates"
        if composite:
            hes_flags = flags[["APC_linked", "OP_linked"]]
            past = candidates[candidates["source"].ne("ONS") &
                              candidates["event_date"].le(candidates["baseline_date"])]
            prevalent = out["STUDY_ID"].isin(past["STUDY_ID"]).astype("boolean")
            history_unknown = baseline.isna() | (~hes_flags.fillna(False).all(axis=1) & ~prevalent)
            out[f"{name}_prevalent"] = prevalent.mask(history_unknown)
            reason.loc[reason.eq("") & prevalent] = "prevalent"
        eligible = reason.eq("").astype("boolean").mask(reason.eq("unknown_linkage"))
        followup_end = candidates["actiheart_id"].map(censor)
        first = candidates.loc[
            ~candidates["history_only"] & candidates["event_date"].gt(candidates["baseline_date"])
            & candidates["event_date"].le(followup_end)
        ].sort_values(["event_date", "source", "code"]).drop_duplicates("actiheart_id").set_index("actiheart_id")
        known_eligible = eligible.fillna(False)
        date = first["event_date"].reindex(out.index).where(known_eligible)
        out[f"{name}_eligible"] = eligible.astype("Int64")
        out[f"{name}_ineligible_reason"] = reason.replace("", pd.NA)
        out[f"{name}_event"] = date.notna().astype("Int64").where(known_eligible)
        out[f"{name}_event_date"] = date
        out[f"{name}_end_date"] = date.fillna(censor).where(known_eligible)
        out[f"{name}_fu_days"] = (out[f"{name}_end_date"] - baseline).dt.days.astype("Int64")
        out[f"{name}_event_source"] = first["source"].reindex(out.index).where(date.notna())
        out[f"{name}_event_code"] = first["code"].reindex(out.index).where(date.notna())
        if name != "ACM":
            out[f"{name}_competing_death"] = (
                date.isna() & death_date.notna() & death_date.eq(out[f"{name}_end_date"])
            ).astype("Int64").where(known_eligible)
        assert date.dropna().gt(baseline[date.notna()]).all()
        assert date.dropna().le(cutoff).all()
        assert out[f"{name}_fu_days"].dropna().gt(0).all()
    assert out.index.is_unique
    for main, sens in PAIRS:
        jointly_eligible = out[f"{main}_eligible"].eq(1) & out[f"{sens}_eligible"].eq(1)
        check = jointly_eligible & out[f"{main}_event_date"].notna()
        assert out.loc[check, f"{sens}_event_date"].le(out.loc[check, f"{main}_event_date"]).all()
    return out


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    log.info("Reading rule table %s", CODE_LIST)
    hes, ons = load_codes()
    cohort = actiheart_baselines(load_linkage_roster(LINKED_ROSTER))
    cohort_ids = cohort["STUDY_ID"].dropna()
    log.info("Actiheart: %d participants, %d missing baselines, %d mapped STUDY_IDs",
             len(cohort), cohort["baseline_date"].isna().sum(), len(cohort_ids))
    parts = extract_hes_events(APC, "APC", cohort_ids, hes)
    parts.extend(extract_hes_events(OP, "OP", cohort_ids, hes))
    death, fatal_events = extract_deaths(cohort_ids, ons)
    events = pd.concat([*parts, *fatal_events], ignore_index=True)[EVENT_COLUMNS].drop_duplicates()
    events["within_source_coverage"] = events["event_date"].le(events["source"].map(SOURCE_END))
    key = ["STUDY_ID", "event_date", "source", "code", "system"]
    for main_name, sens in PAIRS:
        main_keys = set(events.loc[events["outcome"].eq(main_name), key].itertuples(index=False, name=None))
        sens_keys = set(events.loc[events["outcome"].eq(sens), key].itertuples(index=False, name=None))
        assert main_keys <= sens_keys, f"{sens} lost candidate events from {main_name}"
    out = build_followup(cohort, events, death)

    OUTPUT.mkdir(parents=True, exist_ok=True)
    out.to_csv(OUTPUT / "outcomes.csv")
    summary = []
    previous = None
    for name in ["MACE", *STAGES, "MACE_sens"]:
        eligible = out[f"{name}_eligible"].eq(1).fillna(False)
        event = out[f"{name}_event"].eq(1).fillna(False)
        row = {"outcome": name, "eligible": int(eligible.sum()),
               "prevalent": int(out[f"{name}_prevalent"].sum()),
               "events": int(event.sum()), "censored": int((eligible & ~event).sum()),
               "median_fu_days": out[f"{name}_fu_days"].median()}
        if previous is not None and name != "MACE_sens":
            old_event = out[f"{previous}_event"].eq(1).fillna(False)
            old_eligible = out[f"{previous}_eligible"].eq(1).fillna(False)
            row.update(new_events=int((event & ~old_event).sum()),
                       lost_events=int((old_event & ~event).sum()),
                       newly_ineligible=int((old_eligible & ~eligible).sum()),
                       earlier_event=int((event & old_event & out[f"{name}_event_date"].lt(
                           out[f"{previous}_event_date"])).sum()))
            # Save individual changes for in-TRE clinical review only.
            changed = event.ne(old_event) | eligible.ne(old_eligible) | (
                event & old_event & out[f"{name}_event_date"].ne(out[f"{previous}_event_date"]))
            fields = ["STUDY_ID", "baseline_date"] + [f"{stage}_{suffix}" for stage in (previous, name)
                for suffix in ("eligible", "prevalent", "event", "event_date", "event_source", "event_code")]
            out.loc[changed, fields].to_csv(OUTPUT / f"changes_{name}.csv")
        summary.append(row)
        previous = name
    summary = pd.DataFrame(summary)
    summary.to_csv(OUTPUT / "incremental_summary.csv", index=False)
    log.info("Incremental results:\n%s", summary.to_string(index=False))
    events.sort_values(["STUDY_ID", "event_date", "outcome"]).to_csv(OUTPUT / "matched_events.csv", index=False)
    log.info("Wrote %d participants and %d audit candidates to %s", len(out), len(events), OUTPUT)
    log.info("APC end %s, OP end %s (Guide v1.0); mortality end %s (researcher-supplied maximum); "
             "composite end %s (earliest source cutoff); cutoffs inclusive",
             HES_APC_END.date(), HES_OP_END.date(), MORTALITY_END.date(), COMPOSITE_END.date())
    log.info("Composites use HES Main or Main+Sensitivity plus the corresponding underlying ONS causes. "
             "CVM uses ONS only; sensitivity adds unexplained sudden deaths; ACM uses any valid death.")
    log.info("Known death date with unknown/invalid underlying cause: %d",
             (out["death_date"].notna() & out["underlying_cause"].isna() & ~out["death_conflict"]).sum())
    for source in SOURCE_END:
        status = out[f"{source}_linked"]
        log.info("%s linkage: confirmed eligible=%d, unlinked=%d, unknown=%d",
                 source, status.sum(), status.eq(False).sum(), status.isna().sum())
    for name in OUTCOMES:
        event = out[f"{name}_event"]
        sources = out[f"{name}_event_source"].value_counts().to_dict()
        prevalent = int(out[f"{name}_prevalent"].sum()) if name in HES_OUTCOMES else "n/a"
        days = out[f"{name}_fu_days"].dropna()
        log.info("%s: cohort=%d eligible=%d prevalent=%s events=%d censored=%d sources=%s median FU days=%s",
                 name, len(out), len(days), prevalent, event.sum(), event.eq(0).sum(),
                 sources, days.median() if len(days) else "n/a")


if __name__ == "__main__":
    main()

