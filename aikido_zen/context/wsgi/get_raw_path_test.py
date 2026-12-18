import pytest
from .get_raw_path import get_raw_path


@pytest.mark.parametrize(
    "environ, expected",
    [
        ({"RAW_URI": "/a%2Fb/C.zip?x=1#f", "PATH_INFO": "/a/b/C.zip"}, "/a%2Fb/C.zip"),
        ({"REQUEST_URI": "/backups.zip?token=1"}, "/backups.zip"),
        ({"RAW_URI": "http://example.com/backups.zip"}, None),
        ({"SCRIPT_NAME": "/app", "PATH_INFO": "/caf\xc3\xa9 x"}, "/app/caf%C3%A9%20x"),
    ],
)
def test_get_raw_path(environ, expected):
    assert get_raw_path(environ) == expected
