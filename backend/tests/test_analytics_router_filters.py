from routers.analytics import _filters, _weather_clause


def test_filters_no_stream_no_weather():
    stream_filter, weather_filter, params = _filters(None, None, "recorded_at")
    assert stream_filter == ""
    assert weather_filter == ""
    assert params == {"stream_id": None, "weather": None}


def test_filters_stream_only():
    stream_filter, weather_filter, params = _filters("cam0", None, "recorded_at")
    assert stream_filter == "AND stream_id = :stream_id"
    assert weather_filter == ""
    assert params["stream_id"] == "cam0"


def test_filters_weather_only_matches_weather_clause():
    _, weather_filter, params = _filters(None, "Rain", "event_time")
    assert weather_filter == _weather_clause("Rain", "event_time")
    assert params["weather"] == "Rain"


def test_filters_custom_stream_column_for_aliased_table():
    stream_filter, _, _ = _filters("cam0", None, "te.event_time", "te.stream_id")
    assert stream_filter == "AND te.stream_id = :stream_id"


def test_filters_params_are_independent_across_calls():
    _, _, p1 = _filters("cam0", None, "recorded_at")
    p1["start"] = "mutated"
    _, _, p2 = _filters("cam0", None, "recorded_at")
    assert "start" not in p2
