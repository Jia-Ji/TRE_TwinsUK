from pathlib import Path

PROJECT = Path("/project")
RECORDINGS = PROJECT / "Internal_Data/I1334_29.08.2025/Actiheart_Study_GPR_Processed_Files"
OUTCOMES = PROJECT / "DerivedOutcome_V3/mace_011226/outcomes.csv"
OUTCOME_SHEET = 0  # Used only if OUTCOMES points to an Excel workbook.
RECORDING_PATTERN = r"(?P<id>[0-9]+)_.*_GPRProcessedFL(?:Data|Dtata)$"
UNPAD_ACTIHEART_KEY = True  # Matches extract_mace_expanded.py; raw labels retain zeros.
TIME, EPOCH_INDEX, HR, PA = "Real_Time", "timepoint", "bpm", "act"
PA_UNIT = "unit unconfirmed"
EPOCH_MINUTES = 1  # Provisional spacing, verify inside the TRE.
HR_ZERO_IS_MISSING = False  # Retain raw zeros pending device documentation.
CSV_SEPARATOR = ","
ID, BASELINE, DEATH = "actiheart_id", "baseline_date", "death_date"
LINKAGE = ("APC_linked", "OP_linked", "ONS_linked")
ASSUMED_LINKAGE = "linkage_assumed"
ENDPOINTS = ("MACE", "MACE_sens", "CVD", "CVD_sens", "CVM", "CVM_sens", "ACM")
COVERAGE_VERIFIED = False  # Enable only after checking supplied follow-up coverage.
