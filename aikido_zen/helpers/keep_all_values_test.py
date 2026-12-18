from werkzeug.datastructures import MultiDict

from .keep_all_values import keep_all_values


class StarletteMultiDict(list):
    def multi_items(self):
        return self


def test_single_values_stay_values():
    assert keep_all_values(MultiDict([("name", "Doggo"), ("age", "3")])) == {
        "name": "Doggo",
        "age": "3",
    }


def test_repeated_key_keeps_every_value_in_order():
    pairs = [("name", "a"), ("age", "3"), ("name", "b"), ("name", "c")]
    expected = {"name": ["a", "b", "c"], "age": "3"}
    assert keep_all_values(MultiDict(pairs)) == expected
    assert keep_all_values(StarletteMultiDict(pairs)) == expected


def test_plain_dict_is_kept_as_it_is():
    form = {"name": "Doggo"}
    assert keep_all_values(form) is form


class ValueByValueMultiDict(MultiDict):
    def items(self, multi=False):
        raise AssertionError("read the form value by value")


def test_werkzeug_values_are_read_per_key():
    form = ValueByValueMultiDict([("name", "a"), ("name", "b"), ("age", "3")])
    assert keep_all_values(form) == {"name": ["a", "b"], "age": "3"}
