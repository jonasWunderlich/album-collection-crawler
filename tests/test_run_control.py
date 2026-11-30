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
