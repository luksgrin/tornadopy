"""LEGACY note strings of the original Tornado Cash (BN254 / Pedersen).

Format: ``tornado-<currency>-<amount>-<netId>-0x<124 hex chars>`` (unchanged, so
notes from the original client and the real mainnet pools still parse). v2 notes
(``tornado-v2-<curve>-...``) are rejected with a message pointing at the v2 commands.
"""
import re

from ..note import PREFIX as V2_PREFIX
from ..note import NoteError
from ..utils import to_hex
from .crypto import create_deposit

# tornado-<currency>-<amount>-<netId>-0x<124 hex chars>
_NOTE_RE = re.compile(
    r"tornado-(?P<currency>\w+)-(?P<amount>[\d.]+)-(?P<netId>\d+)-0x(?P<note>[0-9a-fA-F]{124})"
)


def parse_note(note_string):
    """Parse a legacy Tornado note into (currency, amount, net_id, deposit).

    Raises :class:`tornadopy.note.NoteError` (a ``ValueError``) on malformed input or
    on a v2 note.
    """
    if note_string.strip().startswith(V2_PREFIX):
        raise NoteError(
            "This is a v2 note (tornado-v2-...). Use the default commands "
            "(`tornado-cli withdraw ...`), not the legacy BN254 ones."
        )
    match = _NOTE_RE.search(note_string)
    if not match:
        raise NoteError("The note has invalid format")

    buf = bytes.fromhex(match.group("note"))
    nullifier = int.from_bytes(buf[:31], "little")
    secret = int.from_bytes(buf[31:62], "little")
    deposit = create_deposit(nullifier, secret)

    return {
        "currency": match.group("currency"),
        "amount": match.group("amount"),
        "netId": int(match.group("netId")),
        "deposit": deposit,
    }


def build_note(currency, amount, net_id, preimage):
    """Assemble the legacy note string for a freshly created deposit."""
    return f"tornado-{currency}-{amount}-{net_id}-{to_hex(preimage, 62)}"
