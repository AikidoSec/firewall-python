from aikido_zen.context import Context
from aikido_zen.context.wsgi import REQUEST_KEYS


class RecordingEnviron(dict):
    def __init__(self, items):
        super().__init__(items)
        self.read = set()

    def __getitem__(self, key):
        self.read.add(key)
        return super().__getitem__(key)

    def get(self, key, default=None):
        self.read.add(key)
        return super().get(key, default)

    def __contains__(self, key):
        self.read.add(key)
        return super().__contains__(key)


def test_request_keys_cover_every_key_the_parser_reads():
    environ = RecordingEnviron(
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
