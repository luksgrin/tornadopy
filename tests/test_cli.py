"""CLI / demo entry points, the legacy flow, and import hygiene."""
import subprocess
import sys

import boa
import pytest
from click.testing import CliRunner

from tornadopy import cli, demo, note, v2

from .conftest import REPO

PREIMAGE = bytes(range(62))


def test_cli_round_trip(curve, keys):
    res = CliRunner().invoke(cli.cli, ["-q", "--curve", curve, "test"], catch_exceptions=False)
    assert res.exit_code == 0, res.output
    assert f"tornado-v2-{curve}-eth-0.1-" in res.output
    assert "balance: 0.1 ETH" in res.output


def test_cli_curve_from_env(keys, curve, monkeypatch):
    monkeypatch.setenv("TORNADO_CURVE", curve)
    res = CliRunner().invoke(cli.cli, ["-q", "test"], catch_exceptions=False)
    assert res.exit_code == 0, res.output
    assert f"tornado-v2-{curve}-" in res.output


def test_demo_default_curve(build_dir, keys, curve):
    if curve != "bls12-381":
        pytest.skip("default curve only")
    out = demo.run()
    assert out["note"].startswith("tornado-v2-bls12-381-eth-0.1-")
    assert out["received"] == 10**17
    assert boa.env.get_balance(out["recipient"]) == 10**17


@pytest.mark.parametrize("args, message", [
    (["withdraw", "tornado-eth-0.1-1-0x" + PREIMAGE.hex(), "0x" + "11" * 20], "legacy (BN254/Pedersen) Tornado note"),
    (["--curve", "bls12-381", "withdraw", note.build_note("bn254", "eth", "0.1", 1, PREIMAGE), "0x" + "11" * 20],
     "This note is for curve bn254, but the selected curve is bls12-381"),
    (["legacy", "withdraw", note.build_note("bls12-381", "eth", "0.1", 1, PREIMAGE), "0x" + "11" * 20],
     "This is a v2 note"),
])
def test_cli_note_mismatch_errors(args, message, monkeypatch):
    monkeypatch.delenv("TORNADO_CURVE", raising=False)
    res = CliRunner().invoke(cli.cli, args)
    assert res.exit_code != 0
    assert message in res.output


def test_cli_missing_instance_is_reported(monkeypatch, tmp_path):
    monkeypatch.setenv("TORNADO_DEPLOYMENTS", str(tmp_path / "none.json"))
    res = CliRunner().invoke(cli.cli, ["--curve", "bn254", "deposit", "eth", "0.1"])
    assert res.exit_code != 0
    assert "There is no bn254 tornado instance" in res.output


def test_legacy_demo_still_works(capsys, monkeypatch):
    """The original BN254 / Pedersen flow (needs the `legacy` extra; CI installs it)."""
    pytest.importorskip("pedersenpy")
    import tornadopy.legacy
    from tornadopy.legacy import demo as legacy_demo

    monkeypatch.setattr(tornadopy.legacy, "_warned", False)  # printed once per process

    legacy_demo.main()
    out = capsys.readouterr()
    assert "WARNING: legacy BN254/Pedersen flow" in out.err
    assert "Deposited note: tornado-eth-0.1-" in out.out
    assert "received 0.1 ETH" in out.out


def test_default_imports_do_not_load_pedersen():
    code = (
        "import sys\n"
        "import tornadopy, tornadopy.cli, tornadopy.demo, tornadopy.proof, tornadopy.stack\n"
        "import tornadopy.trusted_setup, tornadopy.note, tornadopy.config\n"
        "assert 'pedersenpy' not in sys.modules, 'pedersenpy imported by the default path'\n"
    )
    subprocess.run([sys.executable, "-c", code], check=True, cwd=REPO)


def test_v2_deposit_has_no_pedersen():
    d = v2.create_deposit(curve="bls12-381")
    assert d["commitment"] == v2.commitment_hash(d["nullifier"], d["secret"], "bls12-381")
