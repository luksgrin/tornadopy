"""v2 note strings.

A note is everything needed to withdraw a deposit. v2 notes name their scheme and
curve, so they cannot be confused with original Tornado notes::

    tornado-v2-<curve>-<currency>-<amount>-<netId>-0x<124 hex chars>
    e.g. tornado-v2-bls12-381-eth-0.1-31337-0x5c1f...

The 62-byte payload is the deposit ``preimage``: the 31-byte little-endian
nullifier followed by the 31-byte little-endian secret (the same layout as the
original notes). The commitment and nullifier hash are recomputed from it over the
note's curve (:func:`tornadopy.v2.create_deposit`).

The original format, ``tornado-<currency>-<amount>-<netId>-0x<124 hex>``, is parsed
only by :mod:`tornadopy.legacy.note`. Parsing one here (or a note for another curve
than the selected one) raises :class:`NoteError` with a message saying what to do.
"""
import re

from . import v2
from .curves import CURVES, get_curve
from .utils import to_hex

PREFIX = "tornado-v2-"

_BODY_RE = re.compile(
    r"^(?P<currency>\w+)-(?P<amount>[\d.]+)-(?P<netId>\d+)-0x(?P<note>[0-9a-fA-F]{124})$"
)
# The original (legacy) note format, recognised only to reject it with a clear message.
LEGACY_NOTE_RE = re.compile(
    r"^tornado-(?P<currency>\w+)-(?P<amount>[\d.]+)-(?P<netId>\d+)-0x(?P<note>[0-9a-fA-F]{124})$"
)


class NoteError(ValueError):
    """A note string that is malformed, legacy, or for another curve."""


def build_note(curve, currency, amount, net_id, preimage) -> str:
    """Assemble the v2 note string for a deposit made on ``curve``."""
    return f"{PREFIX}{get_curve(curve).id}-{currency}-{amount}-{net_id}-{to_hex(preimage, 62)}"


def note_curve(note: str) -> str:
    """The curve id a v2 note was made for (raises :class:`NoteError` if not a v2 note)."""
    note = note.strip()
    if not note.startswith(PREFIX):
        if LEGACY_NOTE_RE.match(note):
            raise NoteError(
                "This is a legacy (BN254/Pedersen) Tornado note. It can only be used with "
                "the legacy commands (`tornado-cli legacy ...`), not with the v2 flow."
            )
        raise NoteError("The note has invalid format (expected tornado-v2-<curve>-...)")
    rest = note[len(PREFIX):]
    for cid in sorted(CURVES, key=len, reverse=True):  # longest first: ids may contain '-'
        if rest.startswith(cid + "-"):
            return cid
    raise NoteError(
        f"The note names an unknown curve; registered curves: {', '.join(sorted(CURVES))}"
    )


def parse_note(note: str, curve=None) -> dict:
    """Parse a v2 note; with ``curve`` given, also require the note to be for that curve.

    Returns ``{"curve", "currency", "amount", "netId", "deposit"}``, where ``deposit``
    is :func:`tornadopy.v2.create_deposit` recomputed from the note's preimage.
    """
    cid = note_curve(note)
    if curve is not None and get_curve(curve).id != cid:
        raise NoteError(
            f"This note is for curve {cid}, but the selected curve is {get_curve(curve).id}. "
            f"Re-run with --curve {cid} (or TORNADO_CURVE={cid})."
        )
    m = _BODY_RE.match(note.strip()[len(PREFIX) + len(cid) + 1:])
    if not m:
        raise NoteError("The note has invalid format")
    buf = bytes.fromhex(m.group("note"))
    nullifier = int.from_bytes(buf[:31], "little")
    secret = int.from_bytes(buf[31:62], "little")
    return {
        "curve": cid,
        "currency": m.group("currency"),
        "amount": m.group("amount"),
        "netId": int(m.group("netId")),
        "deposit": v2.create_deposit(nullifier, secret, curve=cid),
    }
