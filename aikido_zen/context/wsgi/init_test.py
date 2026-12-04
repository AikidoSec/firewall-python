from aikido_zen.context import Context
from aikido_zen.context.wsgi import REQUEST_KEYS
from aikido_zen.test_utils import RecordingDict


def test_request_keys_cover_every_key_the_parser_reads():
    environ = RecordingDict(
        {
            "REQUEST_METHOD": "GET",
            "PATH_INFO": "/",
            "QUERY_STRING": "",
            "SERVER_NAME": "localhost",
            "SERVER_PORT": "80",
            "REMOTE_ADDR": "1.1.1.1",
            "CONTENT_TYPE": "text/plain",
            "wsgi.url_scheme": "http",
        }
    )
    Context(req=environ, source="flask")
    assert {key for key in environ.read if not key.startswith("HTTP_")} <= REQUEST_KEYS
