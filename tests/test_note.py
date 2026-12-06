"""v2 note strings: round trip, and rejection of legacy / other-curve / malformed notes."""
import pytest

from tornadopy import note, v2
from tornadopy.curves import CURVES
from tornadopy.legacy import note as legacy_note
from tornadopy.note import NoteError

PREIMAGE_HEX = "ab" * 62


@pytest.mark.parametrize("cid", sorted(CURVES))
def test_round_trip(cid):
    d = v2.create_deposit(curve=cid)
    s = note.build_note(cid, "eth", "0.1", 31337, d["preimage"])
    assert s.startswith(f"tornado-v2-{cid}-eth-0.1-31337-0x")
    assert note.note_curve(s) == cid
    for selected in (None, cid):
        p = note.parse_note(s, curve=selected)
        assert (p["curve"], p["currency"], p["amount"], p["netId"]) == (cid, "eth", "0.1", 31337)
        assert p["deposit"] == d


def test_erc20_currency_round_trip():
    d = v2.create_deposit(curve="bls12-381")
    token = "0x5fbdb2315678afecb367f032d93f642f64180aa3"
    s = note.build_note("bls12-381", token, "100", 1, d["preimage"])
    assert note.parse_note(s)["currency"] == token


def test_other_curve_rejected():
    d = v2.create_deposit(curve="bn254")
    s = note.build_note("bn254", "eth", "1", 1, d["preimage"])
    with pytest.raises(NoteError, match="for curve bn254, but the selected curve is bls12-381.*--curve bn254"):
        note.parse_note(s, curve="bls12-381")


def test_legacy_note_rejected_by_v2():
    legacy = f"tornado-eth-0.1-1-0x{PREIMAGE_HEX}"
    with pytest.raises(NoteError, match="legacy .*tornado-cli legacy"):
        note.parse_note(legacy)
    with pytest.raises(NoteError, match="legacy"):
        note.parse_note(legacy, curve="bn254")


def test_v2_note_rejected_by_legacy():
    s = note.build_note("bn254", "eth", "0.1", 1, bytes.fromhex(PREIMAGE_HEX))
    with pytest.raises(NoteError, match="v2 note"):
        legacy_note.parse_note(s)


def test_legacy_round_trip():
    pytest.importorskip("pedersenpy")
    s = legacy_note.build_note("eth", "0.1", 1, bytes.fromhex(PREIMAGE_HEX))
    p = legacy_note.parse_note(s)
    assert (p["currency"], p["amount"], p["netId"]) == ("eth", "0.1", 1)
    assert "curve" not in p["deposit"]


@pytest.mark.parametrize("bad", [
    "",
    "tornado-v2-secp256k1-eth-0.1-1-0x" + PREIMAGE_HEX,          # unknown curve
    "tornado-v2-bls12-381-eth-0.1-1-0x" + PREIMAGE_HEX[:-2],     # short payload
    "tornado-v2-bls12-381-eth-0.1-0x" + PREIMAGE_HEX,            # no netId
    "tornado-v2-bls12-381-eth-0.1-1-0x" + "zz" * 62,             # not hex
])
def test_malformed_rejected(bad):
    with pytest.raises(NoteError):
        note.parse_note(bad)
