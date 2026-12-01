"""Profile mistakes are reported in plain English when the Profile is defined."""

import re
from collections.abc import Callable
from typing import Any, cast

import pytest

from itch import ItchError, Profile, ProfileError, X, alias, field, group


def define(channels: Any, values: Any) -> type[Profile]:
    """Defines a one-Field Profile, `Widget.mode`, the way a Profile file would."""

    class Widget(Profile):
        mode = field(channels=channels, values=values)

    return Widget


@pytest.mark.parametrize(
    ("channels", "values", "message"),
    [
        (
            [],
            {"cinema": []},
            "Widget.mode: `channels` is empty. List the Channels it uses, e.g. channels=[1, 2].",
        ),
        (
            [1, 2],
            {},
            "Widget.mode: `values` is empty. Give each Value a name and its positions, "
            'e.g. "night": [1, 1].',
        ),
        (
            4,
            {"cinema": [0]},
            "Widget.mode: `channels` should be a list, e.g. channels=[4].",
        ),
        (
            [4],
            [[0], [1]],
            'Widget.mode: `values` should be a dict of names and positions, e.g. values={"night": '
            "[1]}.",
        ),
        (
            [4, 17],
            {"cinema": [0, 0]},
            "Widget.mode: Channel 17 doesn't exist. Channels are numbered 1 to 16.",
        ),
        (
            [0],
            {"cinema": [0]},
            "Widget.mode: Channel 0 doesn't exist. Channels are numbered 1 to 16.",
        ),
        (
            ["4"],
            {"cinema": [0]},
            "Widget.mode: Channel '4' doesn't exist. Channels are numbered 1 to 16.",
        ),
        (
            [4, 5, 4],
            {"cinema": [0, 0, 0]},
            "Widget.mode: Channel 4 is listed twice in `channels`.",
        ),
        (
            [4, 5],
            {"cinema": [0], "night": [1, 0]},
            'Widget.mode: "cinema" has 1 position, but mode uses 2 Channels (CH4, CH5). '
            "Give one 1 or 0 per Channel, in that order.",
        ),
        (
            [4, 5],
            {"night": [[1, 0], [1, 1, 0]]},
            'Widget.mode: "night" Encoding 2 has 3 positions, but mode uses 2 Channels (CH4, CH5). '
            "Give one 1 or 0 per Channel, in that order.",
        ),
        (
            [4, 5],
            {"cinema": ["off", "off"]},
            'Widget.mode: "cinema" has "off" for CH4. Use 1 for on or 0 for off.',
        ),
        (
            [4, 5],
            {"cinema": [0, 2]},
            'Widget.mode: "cinema" has 2 for CH5. Use 1 for on or 0 for off.',
        ),
        (
            [4, 5],
            {"cinema": [True, False]},
            'Widget.mode: "cinema" has True for CH4. Use 1 for on or 0 for off.',
        ),
        (
            [4, 5],
            {"cinema": "0 0"},
            'Widget.mode: Value "cinema" should be a list of 1 (on) or 0 (off), one per Channel, '
            'e.g. "cinema": [1, 1]. If it has several Encodings, put one such list per line '
            "inside another list.",
        ),
        (
            [4, 5],
            {"cinema": []},
            'Widget.mode: Value "cinema" should be a list of 1 (on) or 0 (off), one per Channel, '
            'e.g. "cinema": [1, 1]. If it has several Encodings, put one such list per line '
            "inside another list.",
        ),
        (
            [4, 5],
            {"night": [1, [1, 0]]},
            'Widget.mode: Value "night" mixes single positions and lists. Write either one list '
            "like [1, 1], or a list of such lists (one per Encoding).",
        ),
        (
            [4, 5],
            {720: [1, 0]},
            'Widget.mode: the Value name 720 needs quotes, like "720".',
        ),
        (
            [4, 5],
            {"cinema": [0, 0], "movie": [0, 0]},
            'Widget.mode: "cinema" and "movie" are both [0, 0]. If they are two names '
            'for the same setting, make "movie" an alias of "cinema".',
        ),
        (
            [4, 5],
            {"cinema": [0, 0], "night": [[1, 0], [0, 0]]},
            'Widget.mode: "cinema" and "night" Encoding 2 are both [0, 0]. If they are '
            'two names for the same setting, make "night" an alias of "cinema".',
        ),
        (
            [4, 5],
            {"night": [[1, 0], [1, 0]]},
            'Widget.mode: "night" Encoding 1 and "night" Encoding 2 are both [1, 0]. '
            "Remove one of them.",
        ),
        (
            [4, 5],
            {"cinema": [0, 0], "movie": alias("cinemaa")},
            'Widget.mode: alias "movie" points to "cinemaa", but there is no such Value. '
            'Did you mean "cinema"?',
        ),
        (
            [4, 5],
            {"cinema": [0, 0], "movie": alias("cinema"), "film": alias("movie")},
            'Widget.mode: alias "film" points to "movie", which is itself an alias. '
            'Point it at "cinema" instead.',
        ),
        (
            [4, 5],
            {"cinema": [0, 0], "movie": alias("movie")},
            'Widget.mode: alias "movie" points to itself. Point it at a Value, such as "cinema".',
        ),
        (
            [4, 5],
            {"cinema": [0, 0], "movie": alias("film"), "film": alias("movie")},
            'Widget.mode: alias "movie" points to "film", which is itself an alias. '
            'Point it at a Value, such as "cinema".',
        ),
        (
            [4, 5],
            {"cinema": [0, 0], "movie": alias(cast(Any, ["cinema"]))},
            "Widget.mode: alias \"movie\" should name one Value in quotes, not ['cinema'].",
        ),
        (
            [4, 5],
            {"auto": [X, X]},
            'Widget.mode: "auto" has X for every Channel. Set at least one Channel to 1 or 0.',
        ),
        (
            [4, 5],
            {"sd": [0, X], "hd": [1, X]},
            "Widget.mode: CH5 is X in every Value. Remove CH5 from channels, or use it in at "
            "least one Value.",
        ),
        (
            [4, 5],
            {"sd": [0, X], "hd": [X, 1]},
            'Widget.mode: "sd" ([0, X]) and "hd" ([X, 1]) overlap: both match [0, 1]. '
            "Make their positions differ on at least one Channel.",
        ),
        (
            [4, 5],
            {"sd": [[0, X], [0, 1]]},
            'Widget.mode: "sd" Encoding 1 ([0, X]) and "sd" Encoding 2 ([0, 1]) overlap: both '
            "match [0, 1]. Remove the redundant Encoding.",
        ),
        (
            [4, 5, 6],
            {"sd": [[0, X, 1], [0, 1, X]]},
            'Widget.mode: "sd" Encoding 1 ([0, X, 1]) and "sd" Encoding 2 ([0, 1, X]) overlap: '
            "both match [0, 1, 1]. Make their positions differ on at least one Channel.",
        ),
        *[
            (
                [4, 5],
                {"auto": [1, position]},
                f'Widget.mode: "auto" has {shown} for CH5. For a Channel this Value doesn\'t care '
                "about, write X without quotes, imported with `from itch import X`.",
            )
            for position, shown in [("X", '"X"'), ("x", '"x"'), (None, "None")]
        ],
    ],
)
def test_a_mistake_raises_a_plain_profile_error(channels: Any, values: Any, message: str) -> None:
    with pytest.raises(ProfileError, match=f"^{re.escape(message)}$"):
        define(channels, values)


def test_a_profile_error_is_an_itch_error() -> None:
    assert issubclass(ProfileError, ItchError)


def test_a_value_name_listed_twice_is_caught() -> None:
    def define_with_a_repeated_name() -> type[Profile]:
        class Widget(Profile):
            mode = field(
                channels=[4, 5],
                values={
                    "cinema": [0, 0],
                    "night": [1, 0],
                    "cinema": [1, 1],  # noqa: F601
                },
            )

        return Widget

    message = (
        'Widget.mode: the Value "cinema" is listed twice, and Python keeps only the last one. '
        "Give each Value its own name, or make one an alias."
    )
    with pytest.raises(ProfileError, match=f"^{re.escape(message)}$"):
        define_with_a_repeated_name()


def test_a_value_name_listed_twice_is_caught_in_an_annotated_field() -> None:
    def define_with_a_repeated_name() -> type[Profile]:
        class Widget(Profile):
            mode: Any = field([4], {"cinema": [0], "cinema": [1]})  # noqa: F601

        return Widget

    with pytest.raises(ProfileError, match='the Value "cinema" is listed twice'):
        define_with_a_repeated_name()


def test_a_profile_without_source_code_still_loads() -> None:
    namespace: dict[str, Any] = {"Profile": Profile, "field": field}
    exec('class Widget(Profile):\n    mode = field([4], {"cinema": [0]})', namespace)
    assert namespace["Widget"].mode.name == "mode"


@pytest.mark.parametrize(
    "name",
    [
        "set",
        "clear",
        "write",
        "apply",
        "set_all",
        "clear_all",
        "get",
        "get_all",
        "disconnect",
        "rig",
    ],
)
def test_reserved_field_names_fail_when_the_profile_is_defined(name: str) -> None:
    message = f"Widget.{name}: Field `{name}` clashes with a DUT method; give it another name."
    with pytest.raises(ProfileError, match=re.escape(message)):
        type("Widget", (Profile,), {name: field([1], {"enabled": [1]})})


@pytest.mark.parametrize("name", ["_mode", "__mode"])
def test_underscore_field_names_fail_when_the_profile_is_defined(name: str) -> None:
    namespace: dict[str, Any] = {"Profile": Profile, "field": field}
    with pytest.raises(ProfileError, match=r"starts with `_`.*give it another name"):
        # Compile a real class statement so Python mangles __mode before Profile sees it.
        exec(f'class Widget(Profile):\n    {name} = field([1], {{"enabled": [1]}})', namespace)


def test_rig_administration_names_remain_available_for_fields() -> None:
    class Widget(Profile):
        status = field([1], {"enabled": [1]})
        label = field([2], {"labelled": [1]})

    assert Widget.status.name == "status"
    assert Widget.label.name == "label"


def test_a_malformed_position_whose_equality_raises_still_gives_profile_error() -> None:
    class RaisingStr(str):
        def __eq__(self, other: object) -> bool:
            raise ValueError("ambiguous truth value")

    with pytest.raises(
        ProfileError,
        match=r'^Widget\.mode: "auto" has "X" for CH5\. Use 1 for on or 0 for off\.$',
    ):
        define([4, 5], {"auto": [1, RaisingStr("X")]})


def test_a_self_referential_encoding_list_raises_profile_error() -> None:
    cycle: list[Any] = []
    cycle.append(cycle)
    with pytest.raises(
        ProfileError, match=r'^Widget\.mode: "auto" has .* for CH4\. Use 1 for on or 0 for off\.$'
    ):
        define([4], {"auto": cycle})


def test_a_copy_checks_its_own_channels() -> None:
    left = field([1, 2], {"off": [0, 0], "on": [1, 1]})
    with pytest.raises(ProfileError) as raised:
        type("Widget", (Profile,), {"left": left, "right": left.on(channels=[3])})

    assert str(raised.value) == (
        "Widget.right: left.on() needs 2 Channels, one for each of left's (CH1, CH2), "
        "but got 1 Channel (CH3)."
    )


class Elsewhere(Profile):
    left = field([1], {"off": [0], "on": [1]})


def _fields(**values: Any) -> dict[str, Any]:
    """New `left` on CH1 and CH2, and `right` on CH3 and CH4, unless `values` gives others."""
    same = {"off": [0, 0], "on": [1, 1]}
    return {
        "left": field([1, 2], values.get("left", same)),
        "right": field(values.get("right_channels", [3, 4]), values.get("right", same)),
    }


def _with(
    make_group: Callable[[Any, Any], dict[str, Any]], **values: Any
) -> Callable[[], dict[str, Any]]:
    """A builder for a fresh Profile namespace per test run."""

    def build() -> dict[str, Any]:
        fields = _fields(**values)
        return {**fields, **make_group(fields["left"], fields["right"])}

    return build


_make = cast(Any, group)

_GROUP_MISTAKES: dict[str, tuple[Callable[[], dict[str, Any]], str]] = {
    "one-field": (
        _with(lambda left, right: {"both": _make(left)}),
        "Widget.both: group() has 1 Field. Give it two or more Fields that have the same Values.",
    ),
    "nested-group": (
        _with(lambda left, right: {"pair": (p := _make(left, right)), "both": _make(p, left)}),
        "Widget.both: group() takes Fields, not another group. List the Fields instead.",
    ),
    "not-a-field": (
        _with(lambda left, right: {"both": _make(left, "right")}),
        "Widget.both: group() takes Fields, not 'right'.",
    ),
    "listed-twice": (
        _with(lambda left, right: {"both": _make(left, left)}),
        "Widget.both: left is listed twice in group().",
    ),
    "undeclared-field": (
        _with(lambda left, right: {"both": _make(left, field([5], {"off": [0], "on": [1]}))}),
        "Widget.both: group() takes Fields declared on the Profile. Declare each Field as its "
        "own attribute, then list them by name.",
    ),
    "another-profiles-field": (
        _with(lambda left, right: {"both": _make(left, Elsewhere.left)}),
        "Widget.both: group() includes Elsewhere.left, which isn't a Field of Widget. Group "
        "only Fields that Widget declares or inherits.",
    ),
    "different-values": (
        _with(
            lambda left, right: {"both": _make(left, right)},
            right={"off": [0, 0], "high": [1, 1]},
        ),
        'Widget.both: "on" is a Value of left but not of right. Fields in a group need the '
        "same Values.",
    ),
    "empty-value-only-on-left": (
        _with(
            lambda left, right: {"both": _make(left, right)},
            left={"": [0, 0], "on": [1, 1]},
            right={"off": [0, 0], "on": [1, 1]},
        ),
        'Widget.both: "" is a Value of left but not of right. Fields in a group need the '
        "same Values.",
    ),
    "empty-value-only-on-right": (
        _with(
            lambda left, right: {"both": _make(left, right)},
            left={"off": [0, 0], "on": [1, 1]},
            right={"off": [0, 0], "on": [1, 1], "": [1, 0]},
        ),
        'Widget.both: "" is a Value of right but not of left. Fields in a group need the '
        "same Values.",
    ),
    "missing-alias": (
        _with(
            lambda left, right: {"both": _make(left, right)},
            left={"off": [0, 0], "on": [1, 1], "up": alias("on")},
        ),
        'Widget.both: left has "up": alias("on"), but right has no alias "up". Fields in a '
        "group need the same aliases.",
    ),
    "alias-different-target": (
        _with(
            lambda left, right: {"both": _make(left, right)},
            left={"off": [0, 0], "on": [1, 1], "up": alias("on")},
            right={"off": [0, 0], "on": [1, 1], "up": alias("off")},
        ),
        'Widget.both: left has "up": alias("on"), but right has "up": alias("off"). Fields in a '
        "group need the same aliases.",
    ),
    "different-encoding-counts": (
        _with(
            lambda left, right: {"both": _make(left, right)},
            right={"off": [0, 0], "on": [[1, 1], [1, 0]]},
        ),
        'Widget.both: "on" has 1 Encoding in left, but 2 Encodings in right. Fields in a '
        "group need the same Encodings for each Value.",
    ),
    "shared-channel-conflict": (
        _with(
            lambda left, right: {"both": _make(left, right)},
            right_channels=[2, 3],
            right={"off": [1, 0], "on": [1, 1]},
        ),
        'Widget.both: "off" needs CH2 off in left, but on in right. Fields in a group must '
        "agree on the Channels they share.",
    ),
    "reserved-name": (
        _with(lambda left, right: {"set": _make(left, right)}),
        "Widget.set: FieldGroup `set` clashes with a DUT method; give it another name.",
    ),
    "underscore-name": (
        _with(lambda left, right: {"_both": _make(left, right)}),
        "Widget._both: FieldGroup `_both` starts with `_`, which a DUT keeps for itself; give "
        "it another name.",
    ),
}


@pytest.mark.parametrize(
    ("build_namespace", "message"),
    [pytest.param(fn, message, id=name) for name, (fn, message) in _GROUP_MISTAKES.items()],
)
def test_a_group_mistake_raises_a_plain_profile_error(
    build_namespace: Callable[[], dict[str, Any]], message: str
) -> None:
    with pytest.raises(ProfileError, match=f"^{re.escape(message)}$"):
        type("Widget", (Profile,), build_namespace())


@pytest.mark.parametrize(
    "replacement",
    [
        pytest.param(lambda: field([5], {"off": [0], "on": [1]}), id="new-field"),
        pytest.param(lambda: None, id="non-field"),
    ],
)
def test_a_group_must_be_declared_again_when_a_subclass_replaces_a_member(
    replacement: Callable[[], object],
) -> None:
    class Banks(Profile):
        left = field([1], {"off": [0], "on": [1]})
        right = left.on(channels=[2])
        both = group(left, right)

    with pytest.raises(ProfileError) as raised:
        type("Wider", (Banks,), {"left": replacement()})

    assert str(raised.value) == (
        "Wider.both: group() includes Banks.left, but Wider.left replaces it. "
        "Declare both = group(...) again in Wider."
    )


def test_a_field_assigned_to_a_second_name_points_to_on() -> None:
    left = field([1], {"off": [0], "on": [1]})
    with pytest.raises(ProfileError) as raised:
        type("Widget", (Profile,), {"left": left, "right": left})

    assert str(raised.value) == (
        "Widget.right is the Field Widget.left. Give right its own field(), or use "
        "left.on(channels=[...]) for the same Values on other Channels."
    )


def test_a_group_assigned_to_a_second_name_is_rejected() -> None:
    left = field([1], {"off": [0], "on": [1]})
    right = left.on(channels=[2])
    both = group(left, right)
    with pytest.raises(ProfileError) as raised:
        type("Widget", (Profile,), {"left": left, "right": right, "both": both, "all": both})

    assert str(raised.value) == (
        "Widget.all is the FieldGroup Widget.both. Give all its own group()."
    )


def test_reusing_a_field_in_another_profile_keeps_the_original_name() -> None:
    class Widget(Profile):
        mode = field([1], {"off": [0], "on": [1]})

    with pytest.raises(ProfileError) as raised:
        type("Other", (Profile,), {"picture": Widget.mode})

    assert str(raised.value) == (
        "Other.picture is the Field Widget.mode. Give picture its own field(), or use "
        "Widget.mode.on(channels=[...]) for the same Values on other Channels."
    )
    assert Widget.mode.name == "mode"
