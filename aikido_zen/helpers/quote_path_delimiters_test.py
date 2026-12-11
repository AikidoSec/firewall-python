from .quote_path_delimiters import quote_path_delimiters, unquote_path_delimiters


def test_quotes_the_characters_that_end_a_path():
    assert quote_path_delimiters("/a;b?c#d") == "/a%3Bb%3Fc%23d"


def test_quotes_the_characters_urlparse_drops():
    assert quote_path_delimiters("/a\tb\nc\rd") == "/a%09b%0Ac%0Dd"


def test_quotes_a_literal_percent_next_to_a_delimiter():
    assert quote_path_delimiters("/100%/%3B;") == "/100%25/%253B%3B"


def test_leaves_other_characters_as_they_are():
    assert quote_path_delimiters("/ls -la/café") == "/ls -la/café"


def test_unquote_gives_back_the_decoded_path():
    path = "/a;b?c#d/100%/%3B/%2523/e\tf\ng\rh/%0A"
    assert unquote_path_delimiters(quote_path_delimiters(path)) == path


def test_leaves_a_path_without_a_delimiter_as_it_is():
    assert quote_path_delimiters("/%systemroot%/100%") == "/%systemroot%/100%"


def test_quotes_a_path_that_holds_an_escape_sequence_the_reverse_would_rewrite():
    assert quote_path_delimiters("/a%3Bb") == "/a%253Bb"
