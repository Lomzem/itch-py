# Profile, its Fields and Rig work together through members QA shouldn't see in completions.
# pyright: reportPrivateUsage=false

from __future__ import annotations

import ast
import difflib
import inspect
import textwrap
from abc import ABC, abstractmethod
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from enum import Enum
from types import TracebackType
from typing import (
    TYPE_CHECKING,
    Any,
    ClassVar,
    Final,
    Generic,
    Literal,
    LiteralString,
    Never,
    NoReturn,
    Self,
    TypeVar,
    cast,
    overload,
)

from itch._errors import BatchConflictError, ItchError, ProfileError
from itch._rig import ALL_CHANNELS, CHANNELS, REMOVED, ChannelState, Rig, missing

V = TypeVar("V", bound=LiteralString)
P = TypeVar("P", bound="Profile")

_NO_STATE: Any = object()
"""`Profile.apply()`'s state when it is given Fields instead."""

RESERVED = frozenset(
    (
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
    )
)
"""The names a DUT keeps for itself, so no Field can take them. Frozen, as is a DUT's surface:
new Rig features go on `Rig` only, so a Profile that loads today keeps loading (ADR 0001)."""

REMOVED_FROM_DUT = {
    **REMOVED,
    "batch": "Use dut.apply(field=value, ...) to set several Fields in one write.",
}
"""DUT methods removed in itch-py 0.3.0, and what to use instead. Fields may take these names."""


class Alias:
    """Another name for a Value of the same Field. Make one with `alias()`."""

    def __init__(self, target: str) -> None:
        self.target = target


def alias(value: str) -> Alias:
    """Another name for an existing Value, such as `"movie": alias("cinema")`."""
    return Alias(value)


class _DontCare(Enum):
    """The type of `X`."""

    X = "X"

    def __repr__(self) -> str:
        return "X"

    def __str__(self) -> str:
        return "X"


X: Final = _DontCare.X
"""The position of a Channel a Value doesn't care about, as in `"auto": [1, X]`.

Setting the Value leaves that Channel as it is, and reading the Value back accepts either position.
"""

Position = Literal[0, 1] | Literal[_DontCare.X]
"""One Channel in an Encoding: 1 for on, 0 for off, X for don't care."""

Encodings = list[Position] | list[list[Position]] | Alias
"""What a Value is: one Encoding, a list of Encodings, or an alias."""


def field(channels: list[int], values: dict[V, Encodings]) -> Field[V]:
    """Declares a Field: the Channels it uses, and each Value's positions.

    List one position per Channel, in `channels` order: 1 for on, 0 for off, or X for a Channel
    the Value doesn't care about.
    """
    return Field(channels, values)


if TYPE_CHECKING:

    def group(first: Field[V], second: Field[V], /, *more: Field[V]) -> FieldGroup[V]:
        """Two or more Fields with the same Values, set and read as one, such as
        `outputs = group(outputs_1_4, outputs_5_6)`.

        `dut.outputs.set("ntsc")` sets every Field in one write. `dut.outputs.get()` returns the
        Value they all have, and raises `ItchError` if they differ. `print(dut)` shows each Field,
        not the group.
        """
        ...

else:

    def group(*fields: Field[V]) -> FieldGroup[V]:
        """Two or more Fields with the same Values, set and read as one, such as
        `outputs = group(outputs_1_4, outputs_5_6)`.

        `dut.outputs.set("ntsc")` sets every Field in one write. `dut.outputs.get()` returns the
        Value they all have, and raises `ItchError` if they differ. `print(dut)` shows each Field,
        not the group.
        """
        # Type checkers see the signature above, which needs two Fields with the same Values.
        return FieldGroup(fields)


@dataclass(frozen=True, slots=True)
class _Pattern:
    """The Channels an Encoding sets (`mask`), and which of those it turns on (`bits`)."""

    mask: int
    bits: int

    def matches(self, state: int) -> bool:
        return state & self.mask == self.bits

    def covers(self, other: _Pattern) -> bool:
        """Whether every Channel state matching `other` also matches `self`."""
        return not (self.mask & ~other.mask) and (other.bits & self.mask) == self.bits

    def witness(self, other: _Pattern) -> int:
        """A Channel state that matches both, if they overlap."""
        return self.bits | other.bits

    def positions(self, channels: Sequence[int]) -> list[Position]:
        return [
            X if not self.mask >> (channel - 1) & 1 else 1 if self.bits >> (channel - 1) & 1 else 0
            for channel in channels
        ]


def _concrete_positions(channels: Sequence[int], state: int) -> list[Position]:
    """The positions `channels` have in `state`, such as Channels read from a Rig."""
    return [1 if state >> (channel - 1) & 1 else 0 for channel in channels]


@dataclass(frozen=True, slots=True)
class _CompiledTable:
    """A checked Field or group: its Channels, Encodings and aliases."""

    channels: tuple[int, ...]
    encodings: dict[str, tuple[_Pattern, ...]]
    """Each Value's Encodings, Encoding 1 first."""
    aliases: dict[str, str]
    """The Value each alias names."""


class _Control(ABC, Generic[V]):
    """A Field or group: a named attribute of a Profile, with Values to set and read."""

    _kind: ClassVar[str]

    def __init__(self) -> None:
        self.name = "?"
        self._where = "?"
        """The Profile and attribute, such as `AcmeWidget.mode`, for messages."""
        self._owner: type | None = None
        """The class that declared it. Assigning it to another attribute can't change this."""
        self._compiled: _CompiledTable | None = None
        """Set once a Profile has checked it."""

    def __set_name__(self, owner: type, name: str) -> None:
        # Only the first binding counts, so reusing this object can't rename the original.
        # `Profile.__init_subclass__()` reports the reuse: Python would wrap an error raised here.
        if self._owner is None:
            self._owner, self.name, self._where = owner, name, f"{owner.__name__}.{name}"

    def _table(self) -> _CompiledTable:
        assert self._compiled is not None, f"{self._where} hasn't been checked by a Profile"
        return self._compiled

    def _canonical(self, value: str) -> str:
        """The Value a name stands for, following an alias."""
        table = self._table()
        canonical = table.aliases.get(value, value)
        if canonical not in table.encodings:
            names = [*table.encodings, *table.aliases]
            choices = ", ".join(f'"{name}"' for name in names)
            raise ValueError(
                f'{self.name} has no Value "{value}".{_did_you_mean(value, names)} '
                f"Choose one of: {choices}."
            )
        return canonical

    def _select(self, value: str, number: int) -> _Selection:
        """One Encoding of the Value a name stands for. Raises `ValueError` for a bad pick."""
        canonical = self._canonical(value)
        patterns = self._table().encodings[canonical]
        count = len(patterns)
        if type(number) is not int or not 1 <= number <= count:
            allowed = "1" if count == 1 else f"1 to {count}"
            raise ValueError(
                f'{self.name}: "{value}" has {_count(count, "Encoding")}, '
                f"so `encoding` must be {allowed}, not {number!r}."
            )
        return _Selection(self, canonical, number, count, patterns[number - 1])

    def _selections(self, value: str) -> list[_Selection]:
        """Every Encoding of the Value a name stands for, Encoding 1 first."""
        canonical = self._canonical(value)
        patterns = self._table().encodings[canonical]
        return [
            _Selection(self, canonical, number, len(patterns), pattern)
            for number, pattern in enumerate(patterns, 1)
        ]

    def _value_names(self) -> list[str]:
        """Every Value, without the aliases."""
        return list(self._table().encodings)

    @abstractmethod
    def _decode_value(self, state: int) -> str:
        """The Value the Channels in `state` are in. Raises `ItchError` if there is none."""

    @abstractmethod
    def _decode(self, state: int) -> _Selection:
        """The Encoding the Channels in `state` are in. Raises `ItchError` if there is none."""

    @overload
    def __get__(self, dut: None, owner: type | None = None) -> Self: ...
    @overload
    def __get__(self, dut: Profile, owner: type | None = None) -> FieldOnRig[V]: ...
    def __get__(self, dut: Profile | None, owner: type | None = None) -> Self | FieldOnRig[V]:
        if dut is None:
            return self
        return FieldOnRig(self, dut)

    def __set__(self, dut: Profile, value: Never) -> NoReturn:
        # Without this, `dut.mode = "cinema"` would quietly hide the Field and change nothing.
        shown = f'"{value}"' if isinstance(cast(object, value), str) else "..."
        raise AttributeError(
            f"{self.name} is a {self._kind}: change it with dut.apply({self.name}={shown}) or "
            f"dut.{self.name}.set({shown})."
        )


class Field(_Control[V]):
    """One named setting of a Profile, on a fixed set of Channels. Make one with `field()`."""

    _kind = "Field"

    def __init__(
        self,
        channels: list[int],
        values: dict[V, Encodings],
        *,
        _source: Field[Any] | None = None,
    ) -> None:
        super().__init__()
        # Copied as written, so later edits to the caller's lists can't change this Field, or a
        # copy that `on()` makes after this Field's Profile has loaded.
        self._channels = _snapshot(channels)
        self._values = _snapshot(values)
        self._source = _source

    def on(self, channels: list[int]) -> Field[V]:
        """The same Values on other Channels, listed in the order of this Field's `channels`:
        `outputs_5_6 = outputs_1_4.on(channels=[2, 3, 4])`."""
        return Field(channels, cast(dict[V, Encodings], self._values), _source=self)

    def _source_channels(self) -> tuple[int, ...] | None:
        """The source Field's valid Channels, if `self` came from `.on()`."""
        if self._source is None:
            return None
        if self._source._compiled is not None:
            return self._source._compiled.channels
        raw = self._source._channels
        if isinstance(raw, list) and raw:
            items = cast(list[object], raw)
            if all(type(ch) is int and ch in CHANNELS for ch in items):
                return tuple(cast(list[int], items))
        return None

    def _check(self) -> None:
        """Checks the Field as written and compiles its Encodings, once. Raises `ProfileError`."""
        where = self._where
        # Checked as written, since a Profile may have type errors its author didn't see.
        channels, values = self._channels, self._values
        if not isinstance(channels, list):
            example = channels if type(channels) is int else "1, 2"
            raise ProfileError(f"{where}: `channels` should be a list, e.g. channels=[{example}].")
        if not channels:
            raise ProfileError(
                f"{where}: `channels` is empty. List the Channels it uses, e.g. channels=[1, 2]."
            )
        mask = 0
        for channel in cast(list[object], channels):
            if type(channel) is not int or channel not in CHANNELS:
                raise ProfileError(
                    f"{where}: Channel {channel!r} doesn't exist. Channels are numbered 1 to 16."
                )
            if mask & 1 << (channel - 1):
                raise ProfileError(f"{where}: Channel {channel} is listed twice in `channels`.")
            mask |= 1 << (channel - 1)
        checked = tuple(cast(list[int], channels))
        if (source_channels := self._source_channels()) is not None and len(checked) != len(
            source_channels
        ):
            src_listed = ", ".join(f"CH{ch}" for ch in source_channels)
            got_listed = ", ".join(f"CH{ch}" for ch in checked)
            assert self._source is not None
            if self._source._owner is not None:
                source_name = (
                    self._source.name if self._source._owner is self._owner else self._source._where
                )
                raise ProfileError(
                    f"{where}: {source_name}.on() needs {_count(len(source_channels), 'Channel')}, "
                    f"one for each of {source_name}'s ({src_listed}), but got "
                    f"{_count(len(checked), 'Channel')} ({got_listed})."
                )
            raise ProfileError(
                f"{where}: on() needs {_count(len(source_channels), 'Channel')} ({src_listed}), "
                f"but got {_count(len(checked), 'Channel')} ({got_listed})."
            )
        example = _show([1] * len(checked))
        if not isinstance(values, dict):
            raise ProfileError(
                f"{where}: `values` should be a dict of names and positions, "
                f'e.g. values={{"night": {example}}}.'
            )
        if not values:
            raise ProfileError(
                f"{where}: `values` is empty. Give each Value a name and its positions, "
                f'e.g. "night": {example}.'
            )
        seen_by_mask: dict[int, dict[int, tuple[str, str]]] = {}
        """Compiled Encodings indexed by `mask`, then `bits`, for O(1) concrete duplicate checks."""
        encodings: dict[str, tuple[_Pattern, ...]] = {}
        aliases: dict[str, object] = {}
        for value, spec in cast(dict[object, object], values).items():
            if not isinstance(value, str):
                raise ProfileError(
                    f'{where}: the Value name {value!r} needs quotes, like "{value}".'
                )
            if isinstance(spec, Alias):
                aliases[value] = spec.target
                continue
            split = self._split(value, spec, example)
            encodings[value] = tuple(
                self._check_encoding(
                    value,
                    f'"{value}"' if len(split) == 1 else f'"{value}" Encoding {number}',
                    positions,
                    checked,
                    seen_by_mask,
                )
                for number, positions in enumerate(split, 1)
            )
        checked_aliases = self._check_aliases(aliases, list(encodings))
        used = 0
        for pattern_mask in seen_by_mask:
            used |= pattern_mask
        for channel in checked:
            if not used & 1 << (channel - 1):
                raise ProfileError(
                    f"{where}: CH{channel} is X in every Value. Remove CH{channel} from channels, "
                    "or use it in at least one Value."
                )
        self._compiled = _CompiledTable(checked, encodings, checked_aliases)

    def _split(self, value: str, spec: object, example: str) -> list[list[object]]:
        """A Value's Encodings, from one list of positions or a list of such lists."""
        if not isinstance(spec, list) or not spec:
            raise ProfileError(
                f'{self._where}: Value "{value}" should be a list of 1 (on) or 0 (off), one per '
                f'Channel, e.g. "{value}": {example}. If it has several Encodings, put one such '
                "list per line inside another list."
            )
        items = cast(list[object], spec)
        if all(isinstance(item, list) for item in items):
            return cast(list[list[object]], items)
        if any(isinstance(item, list) for item in items):
            raise ProfileError(
                f'{self._where}: Value "{value}" mixes single positions and lists. Write either '
                f"one list like {example}, or a list of such lists (one per Encoding)."
            )
        return [items]

    def _check_encoding(
        self,
        value: str,
        label: str,
        positions: list[object],
        channels: tuple[int, ...],
        seen_by_mask: dict[int, dict[int, tuple[str, str]]],
    ) -> _Pattern:
        """One Encoding, checked against the Field's `channels` and the Encodings `seen` so far."""
        where = self._where
        n = len(channels)
        if len(positions) != n:
            listed = ", ".join(f"CH{channel}" for channel in channels)
            raise ProfileError(
                f"{where}: {label} has {_count(len(positions), 'position')}, but {self.name} uses "
                f"{_count(n, 'Channel')} ({listed}). Give one 1 or 0 per Channel, in that order."
            )
        mask = bits = 0
        for channel, position in zip(channels, positions, strict=True):
            if position is X:
                continue
            # bool is an int too, but True isn't how a Profile writes a position.
            if type(position) is not int or position not in (0, 1):
                shown = f'"{position}"' if isinstance(position, str) else repr(position)
                hint = (
                    "For a Channel this Value doesn't care about, write X without quotes, "
                    "imported with `from itch import X`."
                    if position is None or (type(position) is str and position in ("X", "x"))
                    else "Use 1 for on or 0 for off."
                )
                raise ProfileError(f"{where}: {label} has {shown} for CH{channel}. {hint}")
            mask |= 1 << (channel - 1)
            if position:
                bits |= 1 << (channel - 1)
        if not mask:
            raise ProfileError(
                f"{where}: {label} has X for every Channel. Set at least one Channel to 1 or 0."
            )
        pattern = _Pattern(mask, bits)
        same_mask = seen_by_mask.get(mask)
        if same_mask is not None and (dup := same_mask.get(bits)) is not None:
            other_value, other_label = dup
            hint = (
                "Remove one of them."
                if other_value == value
                else f'If they are two names for the same setting, make "{value}" an alias '
                f'of "{other_value}".'
            )
            both = _show(pattern.positions(channels))
            raise ProfileError(f"{where}: {other_label} and {label} are both {both}. {hint}")
        for other_mask, entries in seen_by_mask.items():
            if other_mask == mask:
                continue
            shared = mask & other_mask
            for other_bits, (other_value, other_label) in entries.items():
                if (bits ^ other_bits) & shared:
                    continue
                other = _Pattern(other_mask, other_bits)
                redundant = other_value == value and (
                    pattern.covers(other) or other.covers(pattern)
                )
                hint = (
                    "Remove the redundant Encoding."
                    if redundant
                    else "Make their positions differ on at least one Channel."
                )
                raise ProfileError(
                    f"{where}: {other_label} ({_show(other.positions(channels))}) and {label} "
                    f"({_show(pattern.positions(channels))}) overlap: both match "
                    f"{_show(_concrete_positions(channels, pattern.witness(other)))}. {hint}"
                )
        seen_by_mask.setdefault(mask, {})[bits] = (value, label)
        return pattern

    def _check_aliases(self, aliases: dict[str, object], values: list[str]) -> dict[str, str]:
        """Each alias's Value, checked against the Field's `values`."""
        where = self._where
        for name, target in aliases.items():
            if not isinstance(target, str):
                raise ProfileError(
                    f'{where}: alias "{name}" should name one Value in quotes, not {target!r}.'
                )
            if target in aliases:
                final = aliases[target]
                if target != name and final in values:
                    instead = f'"{final}" instead'
                elif values:
                    instead = f'a Value, such as "{values[0]}"'
                else:
                    instead = "a Value"
                points = "itself" if target == name else f'"{target}", which is itself an alias'
                raise ProfileError(
                    f'{where}: alias "{name}" points to {points}. Point it at {instead}.'
                )
            if target not in values:
                raise ProfileError(
                    f'{where}: alias "{name}" points to "{target}", but there is no such Value.'
                    + _did_you_mean(target, values)
                )
        return cast(dict[str, str], aliases)

    def _decode_value(self, state: int) -> str:
        return self._decode(state).value

    def _decode(self, state: int) -> _Selection:
        if (found := self._find(state)) is not None:
            return found
        channels = self._table().channels
        listed = ", ".join(f"CH{channel}" for channel in channels)
        positions = _show(_concrete_positions(channels, state))
        raise ItchError(f"{listed} are {positions}, which isn't any Value of {self._where}.")

    def _find(self, state: int) -> _Selection | None:
        """The Encoding matching `state`. `_check()` makes sure there is at most one."""
        for value, patterns in self._table().encodings.items():
            for number, pattern in enumerate(patterns, 1):
                if pattern.matches(state):
                    return _Selection(self, value, number, len(patterns), pattern)
        return None

    def _show(self, state: int) -> str:
        """The Field's Value in `state`, such as `mode="night" (Encoding 2)`."""
        return self._format(self._find(state), state)

    def _format(self, found: _Selection | None, state: int) -> str:
        if found is None:
            positions = _concrete_positions(self._table().channels, state)
            return f"{self.name}={_show(positions)} (no Value)"
        return found.label + (f" (Encoding {found.number})" if found.count > 1 else "")


class FieldGroup(_Control[V]):
    """Two or more Fields with the same Values, set and read as one. Make one with `group()`."""

    _kind = "FieldGroup"

    def __init__(self, fields: tuple[Field[V], ...]) -> None:
        super().__init__()
        self._members = fields

    def _check(self, cls: type, active_fields: dict[str, Field[Any]]) -> None:
        """Checks the group's members are Fields of the Profile `cls`, whose Fields are
        `active_fields`, and compiles its Encodings once. Raises `ProfileError`."""
        members = self._check_members(cls, active_fields)
        if self._compiled is None:
            self._compiled = self._compile(members)

    def _check_members(
        self, cls: type, active_fields: dict[str, Field[Any]]
    ) -> tuple[Field[Any], ...]:
        where, cls_name = self._where, cls.__name__
        # Checked as written, since a Profile may have type errors its author didn't see.
        members = cast(tuple[object, ...], self._members)
        if len(members) < 2:
            raise ProfileError(
                f"{where}: group() has {_count(len(members), 'Field')}. Give it two or more "
                "Fields that have the same Values."
            )
        for member in members:
            if isinstance(member, FieldGroup):
                raise ProfileError(
                    f"{where}: group() takes Fields, not another group. List the Fields instead."
                )
            if not isinstance(member, Field):
                raise ProfileError(f"{where}: group() takes Fields, not {member!r}.")
        fields = cast(tuple[Field[Any], ...], members)
        for index, member in enumerate(fields):
            if any(member is earlier for earlier in fields[:index]):
                raise ProfileError(f"{where}: {member.name} is listed twice in group().")
            # Bound by object, so a subclass can't silently group a Field that replaces one.
            if active_fields.get(member.name) is member:
                continue
            if member._owner is None:
                raise ProfileError(
                    f"{where}: group() takes Fields declared on the Profile. Declare each Field "
                    "as its own attribute, then list them by name."
                )
            if member._owner in cls.__mro__:
                raise ProfileError(
                    f"{cls_name}.{self.name}: group() includes {member._where}, but "
                    f"{cls_name}.{member.name} replaces it. Declare {self.name} = group(...) "
                    f"again in {cls_name}."
                )
            raise ProfileError(
                f"{cls_name}.{self.name}: group() includes {member._where}, which isn't a Field "
                f"of {cls_name}. Group only Fields that {cls_name} declares or inherits."
            )
        return fields

    def _compile(self, members: tuple[Field[Any], ...]) -> _CompiledTable:
        """Merges each pair of member Encodings into one. Raises `ProfileError`."""
        where = self._where
        first, *rest = members
        table = first._table()
        for member in rest:
            other = member._table()
            for a, b in ((first, member), (member, first)):
                values = b._table().encodings
                if (
                    extra := next((v for v in a._table().encodings if v not in values), None)
                ) is not None:
                    raise ProfileError(
                        f'{where}: "{extra}" is a Value of {a.name} but not of {b.name}. Fields '
                        "in a group need the same Values."
                    )
            for name in dict.fromkeys([*table.aliases, *other.aliases]):
                if table.aliases.get(name) != other.aliases.get(name):
                    raise ProfileError(
                        f"{where}: {first.name} has {_alias_text(name, table)}, but {member.name} "
                        f"has {_alias_text(name, other)}. Fields in a group need the same aliases."
                    )
            for value, patterns in table.encodings.items():
                if (count := len(patterns)) != (other_count := len(other.encodings[value])):
                    raise ProfileError(
                        f'{where}: "{value}" has {_count(count, "Encoding")} in {first.name}, but '
                        f"{_count(other_count, 'Encoding')} in {member.name}. Fields in a group "
                        "need the same Encodings for each Value."
                    )
        encodings: dict[str, tuple[_Pattern, ...]] = {}
        for value, patterns in table.encodings.items():
            merged: list[_Pattern] = []
            for number in range(1, len(patterns) + 1):
                result = _merge_selections([member._select(value, number) for member in members])
                if isinstance(result, _Conflict):
                    label = f'"{value}"' if len(patterns) == 1 else f'"{value}" Encoding {number}'
                    raise ProfileError(
                        f"{where}: {label} needs CH{result.channel} "
                        f"{result.needs(result.first)} in {result.first.control.name}, but "
                        f"{result.needs(result.second)} in {result.second.control.name}. Fields in "
                        "a group must agree on the Channels they share."
                    )
                merged.append(result)
            encodings[value] = tuple(merged)
        channels = tuple(sorted({channel for m in members for channel in m._table().channels}))
        return _CompiledTable(channels, encodings, dict(table.aliases))

    def _decode_value(self, state: int) -> str:
        found = [member._find(state) for member in self._members]
        values = {selection.value for selection in found if selection is not None}
        if len(values) == 1 and all(selection is not None for selection in found):
            return values.pop()
        shown = [
            selection.label if selection is not None else member._format(None, state)
            for member, selection in zip(self._members, found, strict=True)
        ]
        raise self._mismatch(found, shown)

    def _decode(self, state: int) -> _Selection:
        found = [member._find(state) for member in self._members]
        picks = {(s.value, s.number) for s in found if s is not None}
        if len(picks) == 1 and all(selection is not None for selection in found):
            value, number = picks.pop()
            return self._select(value, number)
        shown = [
            member._format(selection, state)
            for member, selection in zip(self._members, found, strict=True)
        ]
        raise self._mismatch(found, shown)

    def _mismatch(self, found: list[_Selection | None], shown: list[str]) -> ItchError:
        problem = "match no Value" if all(s is None for s in found) else "disagree"
        return ItchError(f"{self.name} {problem}: {', '.join(shown)}.")


class FieldOnRig(Generic[V]):
    """A Field or group of one DUT, ready to set or read on its Rig."""

    def __init__(self, control: _Control[V], dut: Profile) -> None:
        self._control = control
        self._dut = dut

    def set(self, value: V, encoding: int = 1) -> None:
        """Sets a Value. A Value with several Encodings uses Encoding 1 unless you pick another."""
        self._dut._write(self._control._select(value, encoding))

    def get(self) -> V:
        """The Value the Channels are in now. An alias reads back as the Value it names."""
        return cast(V, self._control._decode_value(self._dut._rig._read_channels()))

    def get_encoding(self) -> Encoding[V]:
        """The Value and which of its Encodings the Channels are in now."""
        return Encoding(self._dut, self._control._decode(self._dut._rig._read_channels()))

    def encodings(self, value: V) -> list[Encoding[V]]:
        """Every Encoding of one Value, to set and test each in turn."""
        return [Encoding(self._dut, selection) for selection in self._control._selections(value)]

    def all_encodings(self) -> list[Encoding[V]]:
        """Every Encoding of every Value. Aliases aren't repeated."""
        return [e for v in self._control._value_names() for e in self.encodings(cast(V, v))]

    def __repr__(self) -> str:
        return f"<{self._control._kind} {self._control._where}>"


class Encoding(Generic[V]):
    """One on/off pattern of a Value. `set()` writes exactly this pattern."""

    def __init__(self, dut: Profile, selection: _Selection) -> None:
        self._dut = dut
        self._selection = selection

    @property
    def value(self) -> V:
        """The Value, such as `"night"`."""
        return cast(V, self._selection.value)

    @property
    def number(self) -> int:
        """Which of the Value's Encodings this is, counting from 1."""
        return self._selection.number

    @property
    def positions(self) -> list[Position]:
        """The Field's Channels in this Encoding, in `channels` order: 1 for on, 0 for off, X for
        don't care. A group lists all its Fields' Channels, lowest Channel first."""
        return self._selection.positions

    def set(self) -> None:
        """Sets the Value using this Encoding."""
        self._dut._write(self._selection)

    def __repr__(self) -> str:
        return self._selection.describe()


Setting = str | tuple[str, int] | Encoding[Any]
"""What `dut.apply()` takes for each Field: a Value or alias, a `(Value, number)` tuple, or an
`Encoding` of that Field."""


class _Selection:
    """One Encoding of one Value of a Field or group, with the Channels it sets."""

    __slots__ = ("control", "count", "number", "pattern", "value")

    def __init__(
        self, control: _Control[Any], value: str, number: int, count: int, pattern: _Pattern
    ) -> None:
        self.control = control
        self.value = value
        """The Value, never an alias."""
        self.number = number
        """Which Encoding, counting from 1."""
        self.count = count
        """How many Encodings the Value has."""
        self.pattern = pattern

    @property
    def positions(self) -> list[Position]:
        """The control's Channels in this Encoding, in `channels` order."""
        return self.pattern.positions(self.control._table().channels)

    @property
    def label(self) -> str:
        """The Field and Value, such as `mode="night"`."""
        return f'{self.control.name}="{self.value}"'

    def describe(self) -> str:
        """Such as `mode="night" Encoding 2 of 3 [1, 1, 0]`."""
        return f"{self.label} Encoding {self.number} of {self.count} {_show(self.positions)}"


@dataclass(frozen=True, slots=True)
class _Conflict:
    """Two Encodings that need one Channel in different positions."""

    channel: int
    first: _Selection
    """The first Encoding that sets the Channel."""
    second: _Selection
    """The Encoding that disagrees with it."""

    def needs(self, selection: _Selection) -> str:
        return "on" if selection.pattern.bits >> (self.channel - 1) & 1 else "off"


def _merge_selections(selections: Sequence[_Selection]) -> _Pattern | _Conflict:
    """One pattern that sets every Encoding in `selections`, or the first Channel where two
    disagree. A Channel one Encoding leaves as X takes the position another one sets."""
    mask = bits = 0
    for selection in selections:
        pattern = selection.pattern
        if clash := mask & pattern.mask & (bits ^ pattern.bits):
            bit = clash & -clash
            first = next(s for s in selections if s.pattern.mask & bit)
            return _Conflict(bit.bit_length(), first, selection)
        mask |= pattern.mask
        bits |= pattern.bits
    return _Pattern(mask, bits)


class Profile:
    """Base class of a DUT model's Profile. Subclass it and declare each Field with `field()`.

    `Rig.connect("bench3", AcmeWidget)` returns a DUT: an `AcmeWidget` that drives its Fields,
    as `dut.mode.set("night")`, and its Rig's Channels with the same verbs as a `Rig`, as
    `dut.set(1, 5)`. Rig administration, such as `dut.rig.status()`, stays on `dut.rig`.

    ```python
    dut = Rig.connect("bench3", AcmeWidget)
    dut.mode.set("night")
    dut.set(1, 5)
    dut.disconnect()

    with Rig.connect("bench3", AcmeWidget) as dut:  # Leaving the block disconnects.
        dut.mode.set("night")
    ```

    A DUT's surface is frozen: the eight Channel verbs, `disconnect`, `rig` and its Fields and
    groups, and nothing new as `Rig` gains features (ADR 0001). A Field or group can't be named
    `set`, `clear`, `write`, `apply`, `set_all`, `clear_all`, `get`, `get_all`, `disconnect` or
    `rig`, or start with `_`, and the list never grows, so a Profile that loads today keeps
    loading.
    """

    _controls: dict[str, _Control[Any]]
    """Every Field and group, by attribute name."""
    _fields: dict[str, Field[Any]]

    def __init_subclass__(cls) -> None:
        # Resolve the same members as Python, including all bases and non-Field overrides.
        members = {
            name: value for base in reversed(cls.__mro__) for name, value in vars(base).items()
        }
        cls._controls = {
            name: value for name, value in members.items() if isinstance(value, _Control)
        }
        cls._fields = {
            name: value for name, value in cls._controls.items() if isinstance(value, Field)
        }
        _check_reuse(cls, cls._controls)
        _check_names(cls._controls)
        for base in reversed(cls.__mro__):
            # Fields of a plain mixin compile in the first Profile that inherits them.
            unchecked: dict[str, Field[Any]] = {
                name: value
                for name, value in vars(base).items()
                if isinstance(value, Field)
                and value._compiled is None
                and cls._fields.get(name) is value
            }
            if unchecked:
                _check_repeated_values(base, unchecked)
                for f in unchecked.values():
                    f._check()
        for control in cls._controls.values():
            if isinstance(control, FieldGroup):
                control._check(cls, cls._fields)

    def __init__(self, *args: object, **kwargs: object) -> None:
        name = type(self).__name__
        raise TypeError(
            f'{name}(rig) was removed in itch-py 0.3.0. Use Rig.connect("bench3", {name}), '
            f"which returns a {name} that owns its Rig."
        )

    def _attach(self, rig: Rig) -> None:
        self._rig = rig

    @property
    def rig(self) -> Rig:
        """The Rig this DUT is wired to, for the rest of what a Rig does: `dut.rig.status()`."""
        return self._rig

    def set(self, *channels: int) -> None:
        """Turns `channels` on, in one write, as `Rig.set()` does: `dut.set(1, 5)`."""
        self._rig.set(*channels)

    def clear(self, *channels: int) -> None:
        """Turns `channels` off, in one write, as `Rig.clear()` does: `dut.clear(3)`."""
        self._rig.clear(*channels)

    def write(self, *, set: Iterable[int] = (), clear: Iterable[int] = ()) -> None:
        """Turns some Channels on and others off, in one write, as `Rig.write()` does:
        `dut.write(set=[1, 5], clear=[3])`."""
        self._rig.write(set=set, clear=clear)

    @overload
    def apply(self, state: int, /, *, mask: int = ALL_CHANNELS) -> None: ...
    @overload
    def apply(self, /, **settings: Setting) -> None: ...
    def apply(self, state: object = _NO_STATE, /, **settings: object) -> None:
        """Writes a 16-bit Channel state, as `Rig.apply()` does: `dut.apply(0x6742)`, or sets
        several Fields in one write: `dut.apply(resolution="1080p", mode=("night", 2))`.

        Each Field or group takes a Value or alias (Encoding 1), a `(Value, number)` tuple, or one
        of its `Encoding`s. Everything is checked before the write, which changes only the
        Channels those Encodings set. If two need a shared Channel in different positions, raises
        `BatchConflictError` and changes nothing.
        """
        if state is not _NO_STATE:
            mask = settings.pop("mask", ALL_CHANNELS)
            if settings:
                raise TypeError(
                    "apply() takes either a Channel state like dut.apply(0x6742) or Fields like "
                    f"dut.apply({next(iter(settings))}=...), not both."
                )
            self._rig.apply(cast(int, state), mask=cast(int, mask))
            return
        if not settings:
            raise ValueError(
                "apply() needs a Channel state or at least one Field, such as "
                f"dut.apply({next(iter(self._fields), 'field')}=...)."
            )
        pattern = _union([self._setting(name, setting) for name, setting in settings.items()])
        self._rig._write_channels(pattern.mask, pattern.bits)

    def set_all(self) -> None:
        """Turns every Channel on, in one write."""
        self._rig.set_all()

    def clear_all(self) -> None:
        """Turns every Channel off: the Clear."""
        self._rig.clear_all()

    def get(self, channel: int) -> bool:
        """Whether the Rig commands Channel `channel` on, read from the Rig now."""
        return self._rig.get(channel)

    def get_all(self) -> ChannelState:
        """The state of all 16 Channels, read from the Rig now in one request."""
        return self._rig.get_all()

    def disconnect(self) -> None:
        """Disconnects the Rig, as `Rig.disconnect()` does: releases this script's Lock and
        closes the connection, leaving the Channels as they are."""
        self._rig.disconnect()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.disconnect()

    def __str__(self) -> str:
        """Every Field's current Value on one line, for a test log. Groups aren't shown, since
        their Fields are."""
        state = self._rig._read_channels()
        return f"{type(self).__name__}({', '.join(f._show(state) for f in self._fields.values())})"

    def _setting(self, name: str, setting: object) -> _Selection:
        """The Encoding one setting of `apply()` names. Raises as `FieldOnRig.set()` does."""
        if (control := self._controls.get(name)) is None:
            names = list(self._controls)
            raise ValueError(
                f'{type(self).__name__} has no Field "{name}".{_did_you_mean(name, names)} '
                f"Choose one of: {', '.join(names)}."
            )
        if isinstance(setting, Encoding):
            selection = cast(Encoding[Any], setting)._selection
            if selection.control is not control:
                raise ValueError(
                    f"{name}: {selection.describe()} is an Encoding of {selection.control.name}, "
                    f"not {name}."
                )
            return selection
        if isinstance(setting, str):
            return control._select(setting, 1)
        if isinstance(setting, tuple) and len(cast(tuple[object, ...], setting)) == 2:
            value, number = cast(tuple[object, object], setting)
            if isinstance(value, str):
                return control._select(value, cast(int, number))
        raise TypeError(
            f"{name} should be a Value, a (Value, number) tuple or an Encoding, not {setting!r}."
        )

    def _write(self, selection: _Selection) -> None:
        """Writes one Encoding, changing only the Channels it sets."""
        self._rig._write_channels(selection.pattern.mask, selection.pattern.bits)

    if not TYPE_CHECKING:
        # Hidden from type checkers, so an editor still flags a misspelt Field or removed method.
        def __getattr__(self, name: str) -> NoReturn:
            raise missing(self, name, REMOVED_FROM_DUT)


def _union(selections: Sequence[_Selection]) -> _Pattern:
    """One write setting every Encoding in `selections`. Raises `BatchConflictError` if two need a
    shared Channel in different positions."""
    merged = _merge_selections(selections)
    if isinstance(merged, _Conflict):
        raise BatchConflictError(
            f"CH{merged.channel}: {merged.first.label} needs {merged.needs(merged.first)}, but "
            f"{merged.second.label} needs {merged.needs(merged.second)}. Set only one of them, or "
            "pick Values that agree. No Channels were changed."
        )
    return merged


def check_profile(profile: object) -> None:
    """Raises `TypeError` unless `profile` is a Profile subclass, for `Rig.connect()`."""
    if not isinstance(profile, type) or not issubclass(profile, Profile) or profile is Profile:
        raise TypeError(f"profile must be a Profile subclass, such as AcmeWidget, not {profile!r}.")


def connected(profile: type[P], rig: Rig) -> P:
    """A DUT of `profile` that owns `rig`, for `Rig.connect()`."""
    dut = profile.__new__(profile)
    dut._attach(rig)
    return dut


def _check_reuse(cls: type, controls: dict[str, _Control[Any]]) -> None:
    """Raises `ProfileError` for a Field or group that a second attribute reuses."""
    for base in reversed(cls.__mro__):
        for name, value in vars(base).items():
            if (
                not isinstance(value, _Control)
                or controls.get(name) is not value
                or (value._owner is base and value.name == name)
            ):
                continue
            value = cast(_Control[Any], value)
            if isinstance(value, Field):
                source = value.name if value._owner is base else value._where
                instead = (
                    f"Give {name} its own field(), or use {source}.on(channels=[...]) for the "
                    "same Values on other Channels."
                )
            else:
                instead = f"Give {name} its own group()."
            raise ProfileError(
                f"{base.__name__}.{name} is the {value._kind} {value._where}. {instead}"
            )


def _check_names(controls: dict[str, _Control[Any]]) -> None:
    """Raises `ProfileError` for a Field or group named after part of a DUT's own surface."""
    for name, control in controls.items():
        if name in RESERVED:
            raise ProfileError(
                f"{control._where}: {control._kind} `{name}` clashes with a DUT method; give it "
                "another name."
            )
        if name.startswith("_"):
            raise ProfileError(
                f"{control._where}: {control._kind} `{name}` starts with `_`, which a DUT keeps "
                "for itself; give it another name."
            )


def _check_repeated_values(cls: type, fields: dict[str, Field[Any]]) -> None:
    """Raises `ProfileError` for a Value name listed twice in one Field.

    Python keeps only the last of two equal dict keys, so this reads the Profile's source.
    A Profile with no source file, typed into a REPL say, isn't checked.
    """
    try:
        tree = ast.parse(textwrap.dedent(inspect.getsource(cls)))
    except (OSError, TypeError, SyntaxError):
        return
    body = tree.body[0].body if tree.body and isinstance(tree.body[0], ast.ClassDef) else []
    for statement in body:
        if isinstance(statement, ast.Assign) and len(statement.targets) == 1:
            target = statement.targets[0]
        elif isinstance(statement, ast.AnnAssign):
            target = statement.target
        else:
            continue
        if not (
            isinstance(target, ast.Name)
            and target.id in fields
            and isinstance(call := statement.value, ast.Call)
        ):
            continue
        values = next((k.value for k in call.keywords if k.arg == "values"), None)
        if values is None and len(call.args) > 1:
            values = call.args[1]
        if not isinstance(values, ast.Dict):
            continue
        seen: set[str] = set()
        for key in values.keys:
            if isinstance(key, ast.Constant) and isinstance(key.value, str):
                if key.value in seen:
                    raise ProfileError(
                        f'{fields[target.id]._where}: the Value "{key.value}" is listed twice, '
                        "and Python keeps only the last one. Give each Value its own name, or "
                        "make one an alias."
                    )
                seen.add(key.value)


def _snapshot(raw: object, depth: int = 3) -> object:
    """A copy of a declaration's lists, dicts and aliases, keeping any mistakes for `_check()`."""
    if depth == 0:
        return raw
    if isinstance(raw, list):
        return [_snapshot(item, depth - 1) for item in cast(list[object], raw)]
    if isinstance(raw, dict):
        return {
            key: _snapshot(item, depth - 1) for key, item in cast(dict[object, object], raw).items()
        }
    if isinstance(raw, Alias):
        return Alias(cast(str, _snapshot(raw.target, depth - 1)))
    return raw


def _alias_text(name: str, table: _CompiledTable) -> str:
    """Such as `"movie": alias("cinema")`, or `no alias "movie"`."""
    if (target := table.aliases.get(name)) is None:
        return f'no alias "{name}"'
    return f'"{name}": alias("{target}")'


def _show(positions: Sequence[object]) -> str:
    """Positions the way a Profile lists them: `[1, 0, X]`."""
    return "[" + ", ".join(str(position) for position in positions) + "]"


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}" + ("" if n == 1 else "s")


def _did_you_mean(name: object, names: list[str]) -> str:
    close = difflib.get_close_matches(str(name), names, n=1)
    return f' Did you mean "{close[0]}"?' if close else ""
