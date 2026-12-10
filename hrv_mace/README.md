# TwinsUK Actiheart viewer

## MATLAB desktop

In an approved MATLAB desktop session inside the TRE, open the folder containing
`view_actiheart.m` and enter this command in the MATLAB Command Window.

```matlab
view_actiheart
```

The MATLAB viewer reads the recordings and supplied outcome CSV directly. It
uses the default paths and mappings documented below. To point it at different
approved local paths, pass the recording folder and outcome CSV as the first two
arguments. Run without arguments to use the configured TRE paths. The app
provides participant search, recording navigation, linked HR and activity axes,
a clinical timeline and a scrollable endpoint table. Zero HR and activity values
are displayed as recorded.

`check_matlab_viewer` passed with synthetic CSVs in MATLAB R2024b. It exercised
the native UI, linked axes, gap handling, the numeric Actiheart ID join, event and
death markers, and switching between calendar and elapsed-time displays. Native
desktop interaction and actual-data display remain to be checked in the TRE.

## Python desktop

Run from this directory inside the TRE with approved Python, pandas 2.x or later, matplotlib and a desktop plotting backend.

```text
python view_data.py
```

The participant box accepts an Actiheart ID or a full recording stem. Press Enter to jump to a recording. Each file remains individually selectable with Previous and Next, including repeat visits. Pan and Zoom operate on the axis under the pointer. The HR and activity panels share the recording time range. Reset zoom restores the full range for the current recording.

## Input mapping

- Recordings live under `/project/Internal_Data/I1334_29.08.2025/Actiheart_Study_GPR_Processed_Files`. The filename prefix before the first underscore is the Actiheart ID, as used by `extract_mace_expanded.py`. The full stem identifies the recording. The viewer preserves leading zeros on display and uses the producer's leading-zero removal for the join key only. It rejects duplicate outcome keys after that conversion and reports unmatched counts in both directions.
- The supplied output defaults to `/project/DerivedOutcome_V3/mace_011226/outcomes.csv`, the basename written by the producer. For an approved Excel copy, set `OUTCOMES` and `OUTCOME_SHEET` in `config.py` and use approved openpyxl.
- The time series use `Real_Time`, `bpm` and `act`. Time parsing follows the producer's day-first and ISO conventions. If calendar timestamps are incomplete, the plot uses elapsed minutes from `timepoint` and the configured epoch. The one-minute epoch and comma delimiter are provisional pending source-file verification. The plots preserve timestamp gaps and missing observations. They retain zero activity and zero HR, with the HR-zero convention configurable once documented. Activity is labelled `act` with its unit unconfirmed.
- Outcome fields use `actiheart_id`, `baseline_date`, `death_date`, the source linkage flags, and the producer's endpoint suffixes `_event`, `_event_date`, `_event_source`, `_event_code`, `_fu_days`, `_eligible`, `_ineligible_reason` and `_prevalent` where present. The displayed endpoints are MACE, MACE_sens, CVD, CVD_sens, CVM, CVM_sens and ACM. The output's codes and indicators are displayed as supplied.
- The clinical axis uses the last recorded epoch as visual time zero. Follow-up and days from baseline refer to the supplied baseline. The plotted event is the first event published for that endpoint and can precede or overlap the selected recording. Events on a recording boundary day have unresolved within-day order. Prevalence appears as a flag when supplied. The participant-level table may lack dates and codes for prevalent disease. Coverage-end markers are disabled pending verification.

## Stage 1 validation

`python check_viewer.py` passed locally with synthetic CSVs and the noninteractive matplotlib backend. It checked day-first timestamps, uneven spacing, aligned HR and activity, missing HR, zero values, a gap, supplied prevalence and death, events before and after the recording, an explicit no-event row, an unmatched recording, duplicate outcome keys, shared axis limits and switching by button and text entry without stale clinical information.

The TRE inputs and TRE desktop backend were unavailable here. In the TRE, run the viewer and compare a few recordings with the CSVs for timestamps, spacing, units, missing values and channel alignment. Check the join and both unmatched counts against the supplied outcome table, and compare event, prevalence, death and linkage display against the corresponding fields. Check desktop pan, zoom, reset and recording switching. Confirm the documented activity units, epoch, HR-zero convention and coverage using approved metadata. Keep participant-level findings and logs in the TRE.
