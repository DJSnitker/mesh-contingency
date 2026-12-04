# Changelog

## 0.2.1 - 2026-12-04

- `MeshLink.listen` hands over only plain direct messages: not a room
  server's posts (`txt_type` 2) or a repeater's command-line replies (1).
  Before, once the radio was logged in to a room server, a post such as
  `help` in the room ran as a command and the reply was posted in the room.
- `testing.FakeMeshCore.dm` takes more of the payload (`txt_type`,
  `signature`).

## 0.2.0 - 2026-12-03

- `MeshLink.send` returns whether the message was delivered (`True` once
  the radio reports an ack, else `False`).
- `Dispatcher` takes `chatting`, a function of a sender's key prefix: for a
  sender it's true for, what isn't a command they may run gets no reply
  (not `unrecognized user or function`).
- `testing.FakeMeshCore` answers `change_contact_flags`, recording each
  change in `flag_changes` and answering with `flags_result`.

## 0.1.0 - 2026-11-23

Released with Mesh Contingency 1.0.0, in its repository (not on PyPI).

First version, taken out of Mesh Contingency 0.12 (its `api.py`,
`registry.py`, `running.py`, `limits.py`, `output.py`, `testing.py`, the `help`
command and the direct-message handling in `bot.py`).

The changes from that code:
- `Context` has `roles` (any object with `is_user`/`is_admin`; `KeyRoles` for
  two sets of keys) and an `extras` dict, in place of Mesh Contingency's
  users, admins, state and limits.
- `Registry` takes the entry point group, and optionally the limits and the
  names of retired commands.
- `Registry.build(radio, roles, send, extras)` replaces `build(admins, radio, state, send)`.
- `Dispatcher` and `MeshLink` are new: the direct-message handling from the bot.
- `SafeOutput` no longer keeps lines for listeners.
