from niya_triage.weekly_hours import from_form


def test_ticking_saturday_and_sunday_sets_them_available():
    week = from_form({
        "mon_on": "1", "mon_start_0": "9", "mon_end_0": "17",
        "sat_on": "1", "sat_start_0": "10", "sat_end_0": "14",
        "sun_on": "1",  # ticked, times left blank
    })
    assert week["sat"] == [(10.0, 14.0)]
    assert week["sun"] == [(9.0, 18.0)]
    assert week["tue"] == []
