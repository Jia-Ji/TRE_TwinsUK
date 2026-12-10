"""Run the viewer acceptance checks using temporary synthetic inputs."""
from pathlib import Path
from tempfile import TemporaryDirectory

import matplotlib

matplotlib.use("Agg")

from view_data import list_recordings, load_events, load_recording, make_viewer


def main():
    with TemporaryDirectory() as directory:
        root = Path(directory)
        dated = root / "00091_1_GPRProcessedFLData.csv"
        dated.write_text("Real_Time,timepoint,bpm,act\n"
                         "02/03/2020 12:00,0,61,0\n"
                         "02/03/2020 12:01,1,,3\n"
                         "02/03/2020 12:03,3,0,8\n")
        elapsed = root / "00092_1_GPRProcessedFLData.csv"
        elapsed.write_text("Real_Time,timepoint,bpm,act\n,0,50,0\n,1,51,7\n")
        no_event = root / "00093_1_GPRProcessedFLData.csv"
        no_event.write_text(dated.read_text())
        outcomes = root / "outcomes.csv"
        outcomes.write_text(
            "actiheart_id,baseline_date,death_date,MACE_prevalent,MACE_event,MACE_event_date,"
            "MACE_event_code,MACE_event_source,MACE_sens_event,MACE_sens_event_date\n"
            "91,2020-01-02,2022-02-01,True,1,2021-02-01,TEST,APC,1,2020-02-01\n"
            "93,2020-01-02,,False,0,,,,0,\n"
        )
        recordings = list_recordings(root)
        events = load_events(outcomes)
        plot, calendar, missing, spacing = load_recording(dated)
        assert calendar and plot.index[0].strftime("%Y-%m-%d") == "2020-03-02"
        assert spacing.dt.total_seconds().tolist() == [60, 120]
        assert missing.to_dict() == {"bpm": 1, "act": 0}
        assert plot["act"].iloc[0] == 0 and plot["bpm"].iloc[-1] == 0
        assert plot.iloc[2].isna().all()
        figure, selector, buttons = make_viewer(recordings, events)
        hr, pa, clinical = figure.axes[:3]
        details = figure.texts[0]
        assert "before recording" in details.get_text() and "after recording" in details.get_text()
        assert "prevalent True" in details.get_text() and "2022-02-01" in details.get_text()
        assert len(clinical.lines) == 5
        hr.set_xlim(hr.get_xlim()[0], hr.get_xlim()[1] - 0.0002)
        assert hr.get_xlim() == pa.get_xlim()
        buttons[1]._observers.process("clicked", None)
        assert "Unknown linkage" in details.get_text() and "TEST" not in details.get_text()
        assert not clinical.lines and pa.get_xlabel().startswith("Elapsed minutes")
        buttons[1]._observers.process("clicked", None)
        assert "no recorded incident event" in details.get_text()
        selector.set_val(dated.stem)
        assert "after recording" in details.get_text() and pa.get_xlabel() == "Recording time"
        duplicate = root / "duplicate.csv"
        duplicate.write_text("actiheart_id,MACE_event\n91,0\n00091,1\n")
        try:
            load_events(duplicate)
        except ValueError as error:
            assert "not unique" in str(error)
        else:
            raise AssertionError("Duplicate outcome join key was accepted")
    print("Synthetic viewer checks passed.")


if __name__ == "__main__":
    main()
