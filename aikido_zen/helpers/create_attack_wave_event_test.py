import pytest
from unittest.mock import MagicMock, patch
from .create_attack_wave_event import (
    create_attack_wave_event,
    extract_request_if_possible,
)
from aikido_zen.storage.attack_wave_detector_store import attack_wave_detector_store
import aikido_zen.test_utils as test_utils


def test_create_attack_wave_event_success():
    """Test successful creation of attack wave event with basic data"""
    context = test_utils.generate_context()

    # Mock the attack_wave_detector_store to return no samples
    with patch.object(
        attack_wave_detector_store, "get_samples_for_ip", return_value=None
    ), patch.object(
        attack_wave_detector_store, "clear_samples_for_ip", return_value=None
    ):

        event = create_attack_wave_event(context)

        assert event is not None
        assert event["type"] == "detected_attack_wave"
        assert event["attack"]["user"] is None
        assert event["attack"]["metadata"] == {}
        assert event["request"] is not None


@patch(
    "aikido_zen.helpers.create_attack_wave_event.get_unixtime_ms",
    return_value=111,
)
def test_create_attack_wave_event_sets_the_time(mock_time):
    context = test_utils.generate_context()

    with patch.object(
        attack_wave_detector_store, "get_samples_for_ip", return_value=None
    ), patch.object(
        attack_wave_detector_store, "clear_samples_for_ip", return_value=None
    ):
        event = create_attack_wave_event(context)

    assert event["time"] == 111


def test_create_attack_wave_event_with_samples():
    """Test attack wave event creation with samples from store"""
    context = test_utils.generate_context()

    # Create sample data (now only method and url)
    samples = [
        {
            "method": "GET",
            "url": "/test1",
        },
        {
            "method": "POST",
            "url": "/test2",
        },
    ]

    # Mock the attack_wave_detector_store to return samples
    with patch.object(
        attack_wave_detector_store, "get_samples_for_ip", return_value=samples
    ), patch.object(
        attack_wave_detector_store, "clear_samples_for_ip", return_value=None
    ):

        event = create_attack_wave_event(context)

        assert event is not None
        assert event["type"] == "detected_attack_wave"
        assert event["attack"]["user"] is None
        assert "samples" in event["attack"]["metadata"]

        # Check that samples are now JSON stringified
        import json

        samples_json = event["attack"]["metadata"]["samples"]
        samples = json.loads(samples_json)

        assert len(samples) == 2

        # Check that samples contain only method and url
        sample1 = samples[0]
        assert sample1["method"] == "GET"
        assert sample1["url"] == "/test1"
        assert "user_agent" not in sample1
        assert "timestamp" not in sample1


def test_create_attack_wave_event_with_user():
    """Test attack wave event creation with user information"""
    context = test_utils.generate_context(user="test_user")

    # Mock the attack_wave_detector_store to return no samples
    with patch.object(
        attack_wave_detector_store, "get_samples_for_ip", return_value=None
    ), patch.object(
        attack_wave_detector_store, "clear_samples_for_ip", return_value=None
    ):

        event = create_attack_wave_event(context)

        assert event["attack"]["user"] == "test_user"
        assert event["attack"]["metadata"] == {}


def test_create_attack_wave_event_with_long_metadata():
    """Test that metadata with long samples is truncated"""
    context = test_utils.generate_context()

    # Create samples with very long values
    long_value = "x" * 5000
    samples = [
        {
            "method": "GET",
            "url": "/test" + long_value,  # Very long url
        },
    ]

    # Mock the attack_wave_detector_store to return samples
    with patch.object(
        attack_wave_detector_store, "get_samples_for_ip", return_value=samples
    ), patch.object(
        attack_wave_detector_store, "clear_samples_for_ip", return_value=None
    ):

        event = create_attack_wave_event(context)

        # The metadata should be truncated to 4096 characters
        metadata_json = event["attack"]["metadata"]
        assert len(metadata_json) <= 4096


def test_create_attack_wave_event_with_multiple_long_metadata_fields():
    """Test that metadata with multiple long sample fields is truncated"""
    context = test_utils.generate_context()

    # Create samples with very long values in multiple fields
    long_value1 = "a" * 5000
    long_value2 = "b" * 6000
    samples = [
        {
            "method": "GET" + long_value1,
            "url": "/test" + long_value2,
        },
    ]

    # Mock the attack_wave_detector_store to return samples
    with patch.object(
        attack_wave_detector_store, "get_samples_for_ip", return_value=samples
    ), patch.object(
        attack_wave_detector_store, "clear_samples_for_ip", return_value=None
    ):

        event = create_attack_wave_event(context)

        # The metadata should be truncated to 4096 characters
        metadata_json = event["attack"]["metadata"]
        assert len(metadata_json) <= 4096


def test_create_attack_wave_event_request_data():
    """Test that request data is correctly extracted from context"""
    context = test_utils.generate_context(
        ip="198.51.100.23",
        route="/test-route",
        headers={"user-agent": "Mozilla/5.0"},
    )

    # Mock the attack_wave_detector_store to return no samples
    with patch.object(
        attack_wave_detector_store, "get_samples_for_ip", return_value=None
    ), patch.object(
        attack_wave_detector_store, "clear_samples_for_ip", return_value=None
    ):

        event = create_attack_wave_event(context)

        request_data = event["request"]
        assert request_data["ipAddress"] == "198.51.100.23"
        assert request_data["source"] == "flask"
        assert request_data["userAgent"] == "Mozilla/5.0"


def test_create_attack_wave_event_no_context():
    """Test attack wave event creation with None context"""

    event = create_attack_wave_event(None)

    # Function returns None when context is None (due to exception handling)
    assert event is None


def test_create_attack_wave_event_exception_handling():
    """Test that exceptions during event creation are handled gracefully"""
    # Create a context that will raise an exception when accessed
    context = MagicMock()
    context.user = "test_user"
    context.remote_address = "1.1.1.1"
    context.source = "test_source"
    # Make get_user_agent raise an exception
    context.get_user_agent.side_effect = Exception("Test exception")

    # Mock the attack_wave_detector_store to raise an exception
    with patch.object(
        attack_wave_detector_store,
        "get_samples_for_ip",
        side_effect=Exception("Store exception"),
    ):
        # This should not raise an exception, but return None
        event = create_attack_wave_event(context)

        # Since we're mocking and causing an exception, the function should handle it
        # and return None based on the exception handling in the function
        assert event is None


def test_extract_request_if_possible_with_valid_context():
    """Test request extraction with valid context"""
    context = test_utils.generate_context(
        ip="198.51.100.23",
        route="/test-route",
        headers={"user-agent": "Mozilla/5.0"},
    )

    request = extract_request_if_possible(context)

    assert request is not None
    assert request["ipAddress"] == "198.51.100.23"
    assert request["source"] == "flask"
    assert request["userAgent"] == "Mozilla/5.0"


def test_extract_request_if_possible_with_none_context():
    """Test request extraction with None context"""
    request = extract_request_if_possible(None)
    assert request is None


def test_extract_request_if_possible_with_minimal_context():
    """Test request extraction with minimal context data"""
    context = test_utils.generate_context()

    request = extract_request_if_possible(context)

    assert request is not None
    assert request["ipAddress"] == "1.1.1.1"
    assert request["source"] == "flask"
    assert request["userAgent"] is None


def test_create_attack_wave_event_empty_metadata():
    """Test attack wave event creation with no samples (empty metadata)"""
    context = test_utils.generate_context()

    # Mock the attack_wave_detector_store to return no samples
    with patch.object(
        attack_wave_detector_store, "get_samples_for_ip", return_value=None
    ), patch.object(
        attack_wave_detector_store, "clear_samples_for_ip", return_value=None
    ):

        event = create_attack_wave_event(context)

        assert event is not None
        assert event["attack"]["metadata"] == {}
        assert event["request"] is not None


def test_create_attack_wave_event_complex_metadata():
    """Test attack wave event creation with complex nested samples"""
    context = test_utils.generate_context()

    # Create complex samples (now only method and url)
    samples = [
        {
            "method": "GET",
            "url": "/complex",
        },
        {
            "method": "POST",
            "url": "/nested",
        },
    ]

    # Mock the attack_wave_detector_store to return samples
    with patch.object(
        attack_wave_detector_store, "get_samples_for_ip", return_value=samples
    ), patch.object(
        attack_wave_detector_store, "clear_samples_for_ip", return_value=None
    ):

        event = create_attack_wave_event(context)

        # Check that samples are now JSON stringified
        import json

        samples_json = event["attack"]["metadata"]["samples"]
        samples = json.loads(samples_json)

        assert len(samples) == 2
        assert samples[0]["method"] == "GET"
        assert samples[1]["method"] == "POST"
        assert samples[0]["url"] == "/complex"
        assert samples[1]["url"] == "/nested"


def test_samples_that_do_not_fit_are_left_out():
    import json

    context = test_utils.generate_context(ip="198.51.100.24")
    urls = ["/a?q=1", "/b?q=" + "x" * 3000, "/c?q=" + "x" * 3000]
    samples = [{"method": "GET", "url": url} for url in urls]
    with patch.object(
        attack_wave_detector_store, "get_samples_for_ip", return_value=samples
    ):
        event = create_attack_wave_event(context)

    sent = json.loads(event["attack"]["metadata"]["samples"])
    assert [sample["url"] for sample in sent] == urls[:2]
