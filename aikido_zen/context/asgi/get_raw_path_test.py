import pytest
from .get_raw_path import get_raw_path


@pytest.mark.parametrize(
    "scope, expected",
    [
        ({"raw_path": b"/a%2Fb/C.zip", "path": "/a/b/C.zip"}, "/a%2Fb/C.zip"),
        ({"raw_path": b"/backups.zip?token=1", "path": "/backups.zip"}, "/backups.zip"),
        ({"raw_path": b"/backups.zip#x", "path": "/backups.zip#x"}, "/backups.zip"),
        ({"raw_path": b"/caf\xc3\xa9", "path": "/caf\xe9"}, "/caf\xc3\xa9"),
        ({"raw_path": b"http://example.com/backups.zip", "path": "/x"}, None),
        ({"path": "/app/caf\xe9 x;v=1"}, "/app/caf%C3%A9%20x;v=1"),
        ({"raw_path": None, "path": "/backups.zip"}, "/backups.zip"),
    ],
)
def test_get_raw_path(scope, expected):
    assert get_raw_path(scope) == expected
