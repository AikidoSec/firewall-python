import pytest
from aikido_zen.helpers.token import (
    Token,
    extract_region_from_token,
    get_token_from_env,
)


# Test Token Class :
def test_token_valid_string():
    token_str = "my_token"
    token = Token(token_str)
    assert str(token) == token_str


def test_token_empty_string():
    with pytest.raises(ValueError):
        Token("")


def test_token_invalid_type():
    with pytest.raises(ValueError):
        Token(123)


def test_token_instance():
    token_str = "my_token"
    token = Token(token_str)
    assert isinstance(token, Token)


# Test get_token_from_env :
def test_get_token_from_env_strips_whitespace(monkeypatch):
    monkeypatch.setenv("AIKIDO_TOKEN", " AIK_RUNTIME_123_456_EU_random\n")
    assert str(get_token_from_env()) == "AIK_RUNTIME_123_456_EU_random"


def test_get_token_from_env_blank(monkeypatch):
    monkeypatch.setenv("AIKIDO_TOKEN", " \n")
    assert get_token_from_env() is None


def test_get_token_from_env_accepts_dashes(monkeypatch):
    monkeypatch.setenv("AIKIDO_TOKEN", "AIK_RUNTIME_1_control-test-install-aikido")
    assert str(get_token_from_env()) == "AIK_RUNTIME_1_control-test-install-aikido"


@pytest.mark.parametrize(
    "token",
    [
        "AIK_RUNTIME_123_456_EU_random\nDB_PASSWORD=x",
        "AIK_RUNTIME_123_456_EU_ran dom",
        "AIK_RUNTIME_123_456_EU_ran\u00e9dom",
        '"AIK_RUNTIME_123_456_EU_random"',
    ],
)
def test_get_token_from_env_invalid_character(monkeypatch, caplog, token):
    monkeypatch.setenv("AIKIDO_TOKEN", token)
    assert get_token_from_env() is None
    assert "AIK_RUNTIME_123" not in caplog.text


# Test extract_region_from_token :
def test_extract_region_from_token_empty():
    assert extract_region_from_token("") == "EU"


def test_extract_region_from_token_none():
    assert extract_region_from_token(None) == "EU"


def test_extract_region_from_token_no_prefix():
    assert extract_region_from_token("my_token") == "EU"


def test_extract_region_from_token_old_format():
    assert extract_region_from_token("AIK_RUNTIME_123_456_random") == "EU"


def test_extract_region_from_token_new_format():
    assert extract_region_from_token("AIK_RUNTIME_123_456_US_random") == "US"


def test_extract_region_from_token_new_format_me():
    assert extract_region_from_token("AIK_RUNTIME_123_456_ME_random") == "ME"


def test_extract_region_from_token_new_format_au():
    assert extract_region_from_token("AIK_RUNTIME_123_456_AU_random") == "AU"
