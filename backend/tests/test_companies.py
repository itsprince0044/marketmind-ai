from app.services.companies import group_of, listings


def test_group_of_picks_the_narrowest_range():
    assert group_of("3674") == "Semiconductors"
    assert group_of("2834") == "Health care"
    assert group_of(None) == "Other" and group_of("9999") == "Other"


def test_listings_read_names_and_groups():
    assert listings()[("AAPL", "US")][0].startswith("Apple")
