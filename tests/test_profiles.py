"""Profiles: driving a DUT by its settings against `itch-sim`."""

import re
from typing import Any

import pytest
from acme_sync import AcmeSync
from acme_widget import AcmeWidget
from scripted_rig import channel_writes, granting_writes

from itch import ItchError, Profile, Rig, X, alias, field, group


def test_setting_a_field_writes_its_channels_and_leaves_the_rest(dut: AcmeWidget) -> None:
    dut.clear_all()
    dut.set(1, 16)
    dut.resolution.set("1080p")
    assert dut.get_all() == 0x8002
    assert dut.resolution.get() == "1080p"


def test_a_set_is_one_mask_write_over_the_fields_channels() -> None:
    with granting_writes() as peer, Rig.connect(peer.url, AcmeWidget) as dut:
        dut.mode.set("night", encoding=2)
    assert channel_writes(peer) == [(0b11_1000, 0b10_1000)]


def test_a_value_sets_encoding_1_unless_told_otherwise(dut: AcmeWidget) -> None:
    dut.mode.set("night")
    assert dut.get_all() & 0x0038 == 0x0008
    dut.mode.set("night", encoding=3)
    assert dut.get_all() & 0x0038 == 0x0018


def test_get_reads_back_any_encoding_as_its_value(dut: AcmeWidget) -> None:
    dut.apply(0x0028, mask=0x0038)
    assert dut.mode.get() == "night"
    encoding = dut.mode.get_encoding()
    assert (encoding.value, encoding.number) == ("night", 2)


def test_an_alias_sets_its_value_and_reads_back_as_it(dut: AcmeWidget) -> None:
    dut.mode.set("night")
    dut.mode.set("movie")
    assert dut.get_all() & 0x0038 == 0x0000
    assert dut.mode.get() == "cinema"


def test_encodings_sweeps_every_encoding_of_a_value(dut: AcmeWidget) -> None:
    seen: list[int] = []
    for encoding in dut.mode.encodings("night"):
        encoding.set()
        assert dut.mode.get_encoding().number == encoding.number
        seen.append(dut.get_all() & 0x0038)
    assert seen == [0x0008, 0x0028, 0x0018]


def test_an_encoding_shows_its_value_number_and_positions(dut: AcmeWidget) -> None:
    encoding = dut.mode.encodings("night")[1]
    assert encoding.positions == [1, 0, 1]
    assert repr(encoding) == 'mode="night" Encoding 2 of 3 [1, 0, 1]'


def test_encodings_of_an_alias_are_its_values(dut: AcmeWidget) -> None:
    assert [(e.value, e.number) for e in dut.mode.encodings("movie")] == [("cinema", 1)]


def test_all_encodings_sweeps_every_value_once(dut: AcmeWidget) -> None:
    sweep = [(e.value, e.number) for e in dut.mode.all_encodings()]
    assert sweep == [("cinema", 1), ("sport", 1), ("night", 1), ("night", 2), ("night", 3)]


def test_an_unknown_value_suggests_the_closest_and_lists_the_choices(dut: AcmeWidget) -> None:
    message = (
        r'mode has no Value "nigth"\. Did you mean "night"\? '
        r'Choose one of: "cinema", "sport", "night", "movie"\.'
    )
    dut.clear_all()
    with pytest.raises(ValueError, match=message):
        dut.mode.set("nigth")  # pyright: ignore[reportArgumentType]
    with pytest.raises(ValueError, match=message):
        dut.mode.encodings("nigth")  # pyright: ignore[reportArgumentType]
    assert dut.get_all() == 0x0000


@pytest.mark.parametrize(
    ("value", "encoding", "message"),
    [
        ("night", 4, r'"night" has 3 Encodings, so `encoding` must be 1 to 3, not 4\.'),
        ("night", 0, r'"night" has 3 Encodings, so `encoding` must be 1 to 3, not 0\.'),
        ("sport", 2, r'"sport" has 1 Encoding, so `encoding` must be 1, not 2\.'),
        ("movie", 2, r'"movie" has 1 Encoding, so `encoding` must be 1, not 2\.'),
    ],
)
def test_an_encoding_out_of_range_says_how_many_there_are(
    dut: AcmeWidget, value: str, encoding: int, message: str
) -> None:
    dut.clear_all()
    with pytest.raises(ValueError, match=message):
        dut.mode.set(value, encoding=encoding)  # pyright: ignore[reportArgumentType]
    assert dut.get_all() == 0x0000


def test_get_raises_when_the_channels_match_no_value(dut: AcmeWidget) -> None:
    dut.apply(0x0010, mask=0x0038)
    message = r"CH4, CH5, CH6 are \[0, 1, 0\], which isn't any Value of AcmeWidget\.mode\."
    with pytest.raises(ItchError, match=message):
        dut.mode.get()
    with pytest.raises(ItchError, match=message):
        dut.mode.get_encoding()


def test_assigning_to_a_field_points_to_apply_and_set(dut: AcmeWidget) -> None:
    with pytest.raises(AttributeError) as raised:
        dut.mode = "cinema"  # pyright: ignore[reportAttributeAccessIssue]
    message = str(raised.value)
    assert re.search(r'dut\.apply\(mode="cinema"\)', message), message
    assert re.search(r'dut\.mode\.set\("cinema"\)', message), message
    assert repr(dut.mode) == "<Field AcmeWidget.mode>"


def test_fields_sharing_a_channel_read_the_same_switch(dut: AcmeWidget) -> None:
    dut.picture.set("bars")
    assert dut.tone.get() == "1khz"
    dut.mode.set("night")
    assert dut.refresh.get() == "50hz"


def test_printing_a_dut_shows_the_positions_of_a_field_that_matches_no_value(
    dut: AcmeWidget,
) -> None:
    dut.clear_all()
    assert str(dut).startswith('AcmeWidget(resolution=[0, 0] (no Value), picture="black"')


class Inherited(AcmeWidget):
    hdmi = field(channels=[8], values={"hdmi off": [0], "hdmi on": [1]})


def test_printing_a_dut_shows_inherited_fields_too(sim: str) -> None:
    with Rig.connect(sim, Inherited) as dut:
        dut.clear_all()
        dut.resolution.set("4k")
        assert str(dut).startswith('Inherited(resolution="4k", picture="black"')
        assert str(dut).endswith('mode="cinema", hdmi="hdmi off")')


def test_mutating_a_declarations_inputs_cannot_change_its_encodings(sim: str) -> None:
    channels = [1, 2]
    enabled: Any = [1, 0]

    class Widget(Profile):
        mode = field(channels, {"enabled": enabled, "off": [0, 0]})

    channels.reverse()
    enabled[1] = 1

    class Wider(Widget):
        # A copy made after the edits still has the Values as Widget declared them.
        copy = Widget.mode.on(channels=[3, 4])

    with Rig.connect(sim, Wider) as dut:
        dut.clear_all()
        encoding = dut.mode.encodings("enabled")[0]
        assert encoding.positions == [1, 0]
        encoding.set()
        assert dut.get_all() == 0x0001
        assert dut.mode.get_encoding().positions == [1, 0]
        dut.copy.set("enabled")
        assert dut.get_all() == 0x0005


def test_fields_from_every_profile_base_support_apply_and_printing(sim: str) -> None:
    class Picture(Profile):
        picture = field([1], {"bars": [1]})

    class Sound(Profile):
        tone = field([2], {"tone": [1]})

    class Widget(Picture, Sound):
        pass

    with Rig.connect(sim, Widget) as dut:
        dut.clear_all()
        dut.apply(picture="bars", tone="tone")
        assert dut.get_all() == 0x0003
        assert dut.picture.get() == "bars"
        assert dut.tone.get() == "tone"
        rendered = str(dut)
        assert 'picture="bars"' in rendered
        assert 'tone="tone"' in rendered


def test_fields_from_a_plain_mixin_support_apply_and_printing(sim: str) -> None:
    class Controls:
        mode = field([1], {"enabled": [1]})

    class Widget(Controls, Profile):
        pass

    with Rig.connect(sim, Widget) as dut:
        dut.clear_all()
        dut.apply(mode="enabled")
        assert dut.get_all() == 0x0001
        assert dut.mode.get() == "enabled"
        assert str(dut) == 'Widget(mode="enabled")'


@pytest.mark.parametrize(("start", "state"), [("clear_all", 0x0004), ("set_all", 0xFFF6)])
def test_a_value_leaves_its_x_channels_as_they_are(sim: str, start: str, state: int) -> None:
    with Rig.connect(sim, AcmeSync) as dut:
        getattr(dut, start)()
        dut.outputs_1_4.set("ntsc_bars")
        assert dut.get_all() == state
        assert dut.outputs_1_4.get() == "ntsc_bars"


def test_a_copy_and_its_source_set_their_own_channels(sim: str) -> None:
    with Rig.connect(sim, AcmeSync) as dut:
        dut.clear_all()
        dut.outputs_1_4.set("1080p23.98")
        dut.outputs_5_6.set("ntsc_bars")
        assert dut.get_all() == 0x0045
        assert dut.outputs_1_4.get() == "1080p23.98"
        assert dut.outputs_5_6.get() == "ntsc_bars"
        # A group isn't printed, since its Fields are.
        assert str(dut) == (
            'AcmeSync(outputs_1_4="1080p23.98", outputs_5_6="ntsc_bars", audio="tone")'
        )
        message = r'^outputs disagree: outputs_1_4="1080p23\.98", outputs_5_6="ntsc_bars"\.$'
        with pytest.raises(ItchError, match=message):
            dut.outputs.get()


def test_a_group_sets_every_field_in_one_write() -> None:
    with granting_writes() as peer, Rig.connect(peer.url, AcmeSync) as dut:
        dut.outputs.set("1080p23.98")
    assert channel_writes(peer) == [(0x00FB, 0x0043)]


def test_a_group_lists_its_encodings_over_its_fields_channels_lowest_first(sim: str) -> None:
    with Rig.connect(sim, AcmeSync) as dut:
        first, second = dut.outputs.encodings("1080psf25")
        assert (first.value, first.number) == ("1080i50", 1)
        assert first.positions == [1, 1, X, 1, 0, 0, 0, 0]
        dut.clear_all()
        second.set()
        assert dut.get_all() == 0x002B
        got = dut.outputs.get_encoding()
        assert (got.value, got.number, got.positions) == ("1080i50", 2, [1, 1, X, 1, 0, 1, 0, 0])
        assert [e.value for e in dut.outputs.all_encodings()].count("1080i50") == 2


class Banks(Profile):
    left = field([1, 2], {"off": [0, 0], "on": [[1, 0], [1, 1]], "high": alias("on")})
    right = left.on(channels=[3, 4])
    both = group(left, right)


def test_a_group_reads_the_value_its_fields_share_in_any_encoding(sim: str) -> None:
    with Rig.connect(sim, Banks) as dut:
        dut.apply(0x0005, mask=0x000F)
        got = dut.both.get_encoding()
        assert (got.value, got.number, got.positions) == ("on", 1, [1, 0, 1, 0])
        dut.apply(0x000D, mask=0x000F)
        assert dut.both.get() == "on"
        message = r'^both disagree: left="on" \(Encoding 1\), right="on" \(Encoding 2\)\.$'
        with pytest.raises(ItchError, match=message):
            dut.both.get_encoding()


@pytest.mark.parametrize(
    ("state", "message"),
    [
        pytest.param(0x0004, 'both disagree: left="off", right="on".', id="different-values"),
        pytest.param(
            0x0002, 'both disagree: left=[0, 1] (no Value), right="off".', id="one-has-no-value"
        ),
        pytest.param(
            0x000A,
            "both match no Value: left=[0, 1] (no Value), right=[0, 1] (no Value).",
            id="none-has-a-value",
        ),
    ],
)
def test_a_group_whose_fields_differ_shows_each_fields_state(
    sim: str, state: int, message: str
) -> None:
    with Rig.connect(sim, Banks) as dut:
        dut.apply(state, mask=0x000F)
        with pytest.raises(ItchError, match=f"^{re.escape(message)}$"):
            dut.both.get()


def test_a_group_takes_the_aliases_of_its_fields(sim: str) -> None:
    with Rig.connect(sim, Banks) as dut:
        dut.clear_all()
        dut.both.set("high")
        assert dut.get_all() == 0x0005
        assert dut.both.get() == "on"
        assert [(e.value, e.number, e.positions) for e in dut.both.encodings("high")] == [
            ("on", 1, [1, 0, 1, 0]),
            ("on", 2, [1, 1, 1, 1]),
        ]


def test_assigning_to_a_group_points_to_apply_and_set(sim: str) -> None:
    with Rig.connect(sim, Banks) as dut:
        with pytest.raises(AttributeError) as raised:
            dut.both = "on"  # pyright: ignore[reportAttributeAccessIssue]
        assert str(raised.value) == (
            'both is a FieldGroup: change it with dut.apply(both="on") or dut.both.set("on").'
        )
        assert repr(dut.both) == "<FieldGroup Banks.both>"


def test_copies_and_groups_from_every_profile_base_follow_python_lookup(sim: str) -> None:
    class Controls:
        left = field([1], {"off": [0], "on": [1]})
        right = left.on(channels=[2])
        both = group(left, right)

    class Widget(Controls, Profile):
        pass

    class Wider(Widget):
        extra = Widget.left.on(channels=[3])

    with Rig.connect(sim, Wider) as dut:
        dut.clear_all()
        dut.apply(both="on", extra="on")
        assert dut.get_all() == 0x0007
        assert dut.both.get() == "on"
        assert str(dut) == 'Wider(left="on", right="on", extra="on")'
