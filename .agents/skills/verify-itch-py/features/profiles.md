# Profile settings

A Profile lets QA write meaningful DUT settings, read Values and batch several
Fields into one update. Conflicting Fields must leave Channel state unchanged.

## Sub-features

- `profiles-field`: set and read a named Value.
- `profiles-batch`: apply several named Fields together.
- `profiles-conflict`: refuse conflicting Fields without changing Channels.
- `profiles-dont-care`: write a Value with `X` positions and leave those Channels as they are.
- `profiles-copy`: drive a Field copied with `.on()` apart from its source.
- `profiles-group`: set a `group()` in one write, and refuse to read it when its Fields differ.

## How to get to it (user POV)

Copy `docs/profile_template.py` beside a QA script, then use
`Rig.connect(url, AcmeWidget)` and the DUT's named Field attributes. The helper
imports that actual template and supplies its owned simulator URL. The `X`,
`.on()` and `group()` steps use `tests/acme_sync.py`, a made-up sync generator.

## Driving it with drive.py

Preconditions: a fresh simulator passes doctor; the Profile template imports.

- **Run:** `uv run python .agents/skills/verify-itch-py/drive.py profiles`.
- **Field:** `dut.resolution.set("1080p")` reads as `"1080p"` and Channel state `0x0002`.
- **Batch:** `dut.apply(resolution="720p", standby="enabled")` reads as state `0x0041`.
- **Conflict:** `dut.apply(picture="bars", tone="silent")` raises `BatchConflictError`
  and state remains `0x0041`.
- **Reconnect:** a new DUT reads resolution `"720p"` and standby `"enabled"`.
- **Group:** after `clear_all()`, `sync.outputs.set("1080p23.98")` reads as state `0x0043`.
- **Copy:** `sync.outputs_5_6.set("ntsc_bars")` reads as state `0x0045`, with
  `outputs_1_4` still `"1080p23.98"`. `"ntsc_bars"` turns CH3 on and leaves CH5
  to CH8 as `X` (so CH7 stays on), while `"1080p23.98"` leaves CH3 as `X`.
- **Group refusal:** `sync.outputs.get()` raises `ItchError` that says the Fields disagree.
- **Copy conflict:** `sync.apply(outputs_1_4="1080p23.98", outputs_5_6="pal")` raises
  `BatchConflictError` and state remains `0x0045`.
- **Group batch:** `sync.apply(outputs="1080i50", audio="tone")` reads as state `0x000F`,
  and a new DUT reads outputs `"1080i50"` and audio `"tone"`.
- **Proof:** transcript captures the Field action, batch Values/state, refusals,
  both printed `AcmeSync(...)` lines, reconnect reads and `PASS profiles`.

## Gotchas

- Both made-up DUTs stand in for real products; neither is a real product Profile.
- A template change that removes these Values is a failed precondition; update
  the journey to the new intended feature, never silently skip the assertions.
- Aliases, non-default Encodings and overlapping compatible batches need further
  mapped journeys when affected by a change.
