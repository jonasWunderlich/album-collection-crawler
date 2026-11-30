from musiccrawler.core.run_control import Phase


def test_phase_counts_and_can_be_skipped():
    with Phase("Test", total=3) as phase:
        for item in ["a", "b", "c"]:
            if phase.stopped:
                break
            phase.step(item)
            if item == "b":
                phase.skip_requested = True
    assert phase.done == 2
    assert phase.skip_requested and not phase.quit_requested


def test_progress_is_throttled(caplog):
    caplog.set_level("INFO")
    with Phase("Viele", total=1000, progress_seconds=60) as phase:
        for i in range(1000):
            phase.step(str(i))
    progress_lines = [r for r in caplog.records if r.getMessage().startswith("[Viele")]
    assert len(progress_lines) == 2  # erster und letzter Eintrag
