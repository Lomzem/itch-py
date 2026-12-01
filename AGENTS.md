## Audience

itch-py serves internal QA engineers with a basic understanding of the DUT and Python. They are capable users who can learn unfamiliar concepts; advanced Python knowledge and detailed product knowledge are not prerequisites. They have access to AI assistance. Type safety helps both engineers and their AI tools understand and use the API.

Focus on controlling and reading DUT switch configurations within existing QA procedures. Surrounding scripts and tools handle DUT pass/fail decisions, test-run organisation and reports. Broader test management needs an actual internal workflow to justify it.

## Design priority

The QA engineer's user experience is the top priority. Optimise for one engineer running one script per Rig. Extra user steps or bookkeeping to handle rare multi-client or failure cases need a concrete justification.

Accept additional library implementation complexity when it provides concrete, maintainable improvements to validation, error messages, editor completion or type checking.

Use convenient defaults when intent is unambiguous. Report ambiguity with a concrete way for the engineer to resolve it.

## Development stage

itch-py is in alpha, with no users yet. Breaking changes are acceptable during alpha. Keep documentation and examples consistent with the current API; revisit compatibility expectations when users begin relying on it.

### Verification

For simulator-backed Python and CLI user journeys, use
[verify-itch-py](.agents/skills/verify-itch-py/SKILL.md), including its feature map.

### Enforced contracts

| Contract | Enforcement |
| --- | --- |
| Validated Profile Channels and compiled Encodings stay consistent after the caller edits its input lists, including for a later `.on()` copy. | `Field.__init__()` snapshots Channels and Values; `test_mutating_a_declarations_inputs_cannot_change_its_encodings`. |
| Profile batch writes, groups and display see the same inherited controls as Python attribute lookup, and overridden group members or reused descriptors fail at load time. | `Profile.__init_subclass__()` resolves `_controls`/`_fields` across the full MRO, re-checks group member identity, and rejects descriptor reuse; `test_fields_from_every_profile_base_support_apply_and_printing`, `test_copies_and_groups_from_every_profile_base_follow_python_lookup`, `test_a_group_must_be_declared_again_when_a_subclass_replaces_a_member`, `test_reusing_a_field_in_another_profile_keeps_the_original_name`. |
| `group()` rejects single-Field and mixed-Value calls in editors as well as at Profile load time. | Invariant `V` on `_Control[V]` and two-argument `group()` typing in `src/itch/_profile.py`; `tests/check_profile_types.py` under `uv run pyright`. |

## Repository split

This repo owns the Python client. Firmware, simulator and protocol live in [Lomzem/itch](https://github.com/Lomzem/itch), usually checked out alongside it.
Before changing the protocol, coordinating work across repos, or handling CI or releases, read `../itch/docs/agents/project.md`, or its [GitHub copy](https://github.com/Lomzem/itch/blob/main/docs/agents/project.md).

## Public repo

`github.com/Lomzem/itch-py` is public to enable free CodeRabbit reviews. Expected use is internal only, with no external customers. QA installs it straight from GitHub. Profiles for real AJA products live outside this repo, along with AJA product names and switch meanings. Examples, docs and tests use a made-up DUT.
