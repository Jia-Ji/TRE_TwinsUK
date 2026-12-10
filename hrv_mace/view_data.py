"""Read-only desktop viewer for Actiheart recordings and supplied outcomes."""
import re

import matplotlib.dates as mdates
import matplotlib.pyplot as plt
from matplotlib.widgets import Button, TextBox
import pandas as pd

import config as cfg


def read_table(path, sheet=0, **kwargs):
    if path.suffix.lower() == ".xlsx":
        return pd.read_excel(path, sheet_name=sheet, **kwargs)
    return pd.read_csv(path, sep=cfg.CSV_SEPARATOR, **kwargs)


def join_key(identifier):
    if cfg.UNPAD_ACTIHEART_KEY and re.fullmatch(r"[0-9]+", identifier):
        return identifier.lstrip("0") or "0"
    return identifier


def list_recordings(directory):
    recordings = []
    for path in sorted(directory.iterdir()):
        if not path.is_file() or path.suffix.lower() not in {".csv", ".xlsx"}:
            continue
        match = re.fullmatch(cfg.RECORDING_PATTERN, path.stem, re.I)
        if match:
            recordings.append((match["id"], path))
        else:
            print(f"Skipped unrecognised recording filename: {path.name}")
    if not recordings:
        raise ValueError("No recognised Actiheart recordings found.")
    return recordings


def parse_dates(values):
    # The producer uses day-first dates and ISO dates, and masks legacy sentinels.
    text = values.astype("string").str.strip().replace("", pd.NA)
    iso = text.str.match(r"\d{4}-\d{2}-\d{2}", na=False)
    dates = pd.to_datetime(text.where(~iso), format="mixed", dayfirst=True, errors="raise")
    dates = dates.fillna(pd.to_datetime(text.where(iso), format="ISO8601", errors="raise"))
    return dates.mask(dates.dt.normalize().isin(pd.to_datetime(["1800-01-01", "1801-01-01"])))


def load_recording(path):
    data = read_table(path, usecols=lambda column: column in {cfg.TIME, cfg.EPOCH_INDEX, cfg.HR, cfg.PA})
    if data.empty or not {cfg.HR, cfg.PA}.issubset(data.columns):
        raise ValueError("Recording is empty or is missing bpm or act.")
    values = data[[cfg.HR, cfg.PA]].apply(pd.to_numeric)
    dates = parse_dates(data[cfg.TIME]) if cfg.TIME in data else None
    calendar = dates is not None and dates.notna().all()
    epoch = pd.Timedelta(minutes=cfg.EPOCH_MINUTES)
    if calendar:
        time = dates
        step = epoch
    else:
        # Use recorded epoch indices, so missing epochs remain visible.
        index = pd.to_numeric(data[cfg.EPOCH_INDEX])
        time = (index - index.iloc[0]) * cfg.EPOCH_MINUTES
        step = cfg.EPOCH_MINUTES
    spacing = time.diff().iloc[1:]
    if time.isna().any() or not spacing.gt(step * 0).all():
        raise ValueError("Recording time must be present and strictly increasing.")
    if cfg.HR_ZERO_IS_MISSING:
        values[cfg.HR] = values[cfg.HR].mask(values[cfg.HR].eq(0))
    missing = values.isna().sum()
    # Insert NaNs only for rendering; these are excluded from missing-row counts.
    values.index = pd.Index(time)
    gap_times = (time.shift() + step)[time.diff().gt(step)]
    plot = pd.concat([values, pd.DataFrame(index=pd.Index(gap_times), columns=values.columns,
                                           dtype=float)]).sort_index() if len(gap_times) else values
    return plot, calendar, missing, spacing


def load_events(path):
    data = read_table(path, cfg.OUTCOME_SHEET, dtype="string")
    if not {cfg.ID, "MACE_event"}.issubset(data.columns):
        raise ValueError("Expected actiheart_id and MACE_event in the supplied outcomes.")
    keys = data[cfg.ID].str.strip()
    if keys.isna().any() or keys.eq("").any():
        raise ValueError("Blank outcome identifier.")
    keys = keys.map(join_key)
    if keys.duplicated().any():
        raise ValueError("Outcome identifiers are not unique after applying the producer's ID rule.")
    for column in data:
        if column in {cfg.BASELINE, cfg.DEATH} or column.endswith(("_event_date", "_end_date")):
            data[column] = parse_dates(data[column])
    return data.set_index(keys)


def display(value):
    return "unknown" if pd.isna(value) else str(value)


def date_label(value):
    return "unknown" if pd.isna(value) else value.strftime("%Y-%m-%d")


def draw_clinical(axis, row, start, end):
    baseline = row.get(cfg.BASELINE)
    death = row.get(cfg.DEATH)
    links = ", ".join(f"{column.split('_')[0]} {display(row.get(column))}" for column in cfg.LINKAGE)
    linkage = f"{links}   |   assumed linkage flag {display(row.get(cfg.ASSUMED_LINKAGE))}"
    if row.empty:
        linkage = "Unknown linkage (no matching outcome row)"
    lines = [f"{linkage}   |   supplied baseline {date_label(baseline)}"]
    lines.append("Endpoint   |   date and timing   |   code / source   |   days from supplied baseline   |   follow-up")
    calendar = pd.notna(end)
    death_lane = len(cfg.ENDPOINTS) + 1
    axis.set_yticks(range(death_lane + 1), ["Recording", *cfg.ENDPOINTS, "Death"], fontsize=8)
    axis.set_xlabel("Years relative to last recorded epoch" if calendar else "Calendar placement unavailable")
    if calendar:
        axis.axvline(0, color="0.8", linewidth=1)
        axis.plot([(start - end) / pd.Timedelta(days=365.25), 0], [0, 0], "o-", color="0.3")
    for lane, endpoint in enumerate(cfg.ENDPOINTS, 1):
        flag = display(row.get(f"{endpoint}_event"))
        date = row.get(f"{endpoint}_event_date")
        prevalent = row.get(f"{endpoint}_prevalent")
        eligible = row.get(f"{endpoint}_eligible")
        reason = row.get(f"{endpoint}_ineligible_reason")
        followup = row.get(f"{endpoint}_fu_days")
        if row.empty or f"{endpoint}_event" not in row:
            lines.append(f"{endpoint}   |   unavailable")
            continue
        timing = "event status unknown"
        if flag in ("0", "0.0", "False"):
            timing = "no recorded incident event"
        if flag in ("1", "1.0", "True"):
            timing = "recorded event, date unknown"
        days = "unknown"
        if pd.notna(date):
            timing = date_label(date)
            if calendar:
                # A date-only event on a boundary day has unknown within-day order.
                day = date.normalize()
                if day < start.normalize():
                    relation = "before recording"
                elif day > end.normalize():
                    relation = "after recording"
                elif day in (start.normalize(), end.normalize()):
                    relation = "recording boundary day"
                else:
                    relation = "during recording"
                timing += f" ({relation})"
                axis.plot((date - end) / pd.Timedelta(days=365.25), lane, "o", color="tab:red")
            if pd.notna(baseline):
                days = str((date.normalize() - baseline.normalize()).days)
        code = display(row.get(f"{endpoint}_event_code"))
        source = display(row.get(f"{endpoint}_event_source"))
        status = f"eligible {display(eligible)}"
        if f"{endpoint}_prevalent" in row:
            status += f", prevalent {display(prevalent)}"
        if pd.notna(reason):
            status += f", {reason}"
        lines.append(f"{endpoint}   |   {timing}   |   {code} / {source}   |   {days}   |   "
                     f"{display(followup)} days   |   {status}")
        followup_end = row.get(f"{endpoint}_end_date")
        if calendar and cfg.COVERAGE_VERIFIED and pd.isna(date) and pd.notna(followup_end):
            axis.plot((followup_end - end) / pd.Timedelta(days=365.25), lane, "|", color="tab:blue")
    if calendar and pd.notna(death):
        axis.plot((death - end) / pd.Timedelta(days=365.25), death_lane, "x", color="0.2")
    lines.append(f"Death date {date_label(death)}   |   coverage end {'per verified outcome data' if cfg.COVERAGE_VERIFIED else 'unverified'}")
    axis.set_ylim(-0.5, death_lane + 0.5)
    return "\n".join(lines)


def draw_recording(axes, details, identifier, path, row):
    hr, pa, clinical = axes
    for axis in axes:
        axis.clear()
    details.set_text("")
    hr.set_title(f"Participant {identifier}   |   {path.stem}", loc="left", fontsize=10)
    plot, calendar, missing, spacing = load_recording(path)
    hr.plot(plot.index, plot[cfg.HR], ".-", markersize=1, linewidth=0.7)
    pa.plot(plot.index, plot[cfg.PA], ".-", markersize=1, linewidth=0.7, color="tab:green")
    hr.set_ylabel("HR (bpm)")
    pa.set_ylabel(f"act ({cfg.PA_UNIT})")
    # Reset formatters after switching between calendar and elapsed recordings.
    if calendar:
        locator = mdates.AutoDateLocator()
        pa.xaxis.set_major_locator(locator)
        pa.xaxis.set_major_formatter(mdates.ConciseDateFormatter(locator))
    else:
        hr.xaxis.units = pa.xaxis.units = None
        pa.ticklabel_format(axis="x", style="plain")
    pa.set_xlabel("Recording time" if calendar else "Elapsed minutes (configured epoch)")
    hr.tick_params(labelbottom=False)
    start, end = plot.index[[0, -1]]
    span = end - start
    median = str(spacing.median()) if len(spacing) else "unknown"
    summary = (f"First-to-last span {span}{'' if calendar else ' min'}   |   median spacing {median}"
               f"{'' if calendar or not len(spacing) else ' min'}   |   gap threshold {cfg.EPOCH_MINUTES} min"
               f"   |   missing rows HR {missing[cfg.HR]}, PA {missing[cfg.PA]}")
    details.set_text(summary + "\n" + draw_clinical(clinical, row, start if calendar else None,
                                                     end if calendar else None))


def make_viewer(recordings, outcomes):
    # Keep pan and zoom while omitting the default toolbar's file export.
    from matplotlib.backend_bases import NavigationToolbar2

    with plt.rc_context({"toolbar": "None", "keymap.save": []}):
        fig, hr = plt.subplots(figsize=(13, 9))
    hr.set_position([0.12, 0.73, 0.84, 0.15])
    pa = fig.add_axes([0.12, 0.53, 0.84, 0.15], sharex=hr)
    clinical = fig.add_axes([0.12, 0.32, 0.84, 0.15])
    details = fig.text(0.04, 0.27, "", va="top", fontsize=9)
    status = fig.text(0.04, 0.025, "", fontsize=9)
    selector = TextBox(fig.add_axes([0.12, 0.93, 0.22, 0.04]), "Participant # ")
    buttons = [Button(fig.add_axes([x, 0.93, 0.09, 0.04]), label)
               for x, label in zip((0.36, 0.46, 0.59, 0.69, 0.79),
                                   ("Previous", "Next", "Pan", "Zoom", "Reset zoom"))]
    toolbar = NavigationToolbar2(fig.canvas)
    index = 0

    def select(position):
        nonlocal index
        index = position % len(recordings)
        identifier, path = recordings[index]
        key = join_key(identifier)
        row = outcomes.loc[key] if key in outcomes.index else pd.Series(dtype=object)
        status.set_text(f"Recording {index + 1} / {len(recordings)}")
        toolbar.update()
        try:
            draw_recording((hr, pa, clinical), details, identifier, path, row)
        except (KeyError, ValueError, OSError) as error:
            for axis in (hr, pa, clinical):
                axis.clear()
            details.set_text(f"Could not display {path.name}\n{error}")
        toolbar.push_current()
        fig.canvas.draw_idle()

    def find(text):
        target = text.strip()
        for position, (identifier, path) in enumerate(recordings):
            if target in (identifier, path.stem) or join_key(identifier) == join_key(target):
                select(position)
                return
        status.set_text("No recording matched that participant ID or recording stem.")
        fig.canvas.draw_idle()

    selector.on_submit(find)
    for button, callback in zip(buttons, (lambda: select(index - 1), lambda: select(index + 1),
                                         toolbar.pan, toolbar.zoom, toolbar.home)):
        button.on_clicked(lambda _, callback=callback: callback())
    select(0)
    return fig, selector, buttons


def main():
    try:
        recordings = list_recordings(cfg.RECORDINGS)
        outcomes = load_events(cfg.OUTCOMES)
    except (OSError, ValueError, ImportError) as error:
        raise SystemExit(f"Viewer input error: {error}") from error
    recording_keys = {join_key(identifier) for identifier, _ in recordings}
    print(f"Recording IDs without outcome rows: {len(recording_keys - set(outcomes.index))}")
    print(f"Outcome IDs without recordings: {len(set(outcomes.index) - recording_keys)}")
    import matplotlib
    if matplotlib.get_backend().lower() in {"agg", "pdf", "ps", "svg", "cairo", "template"}:
        raise SystemExit("An approved interactive matplotlib backend is required.")
    viewer = make_viewer(recordings, outcomes)
    plt.show()


if __name__ == "__main__":
    main()
