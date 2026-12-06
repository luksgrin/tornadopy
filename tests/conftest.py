import os
from pathlib import Path

import boa
import boa.interpret
import pytest

from tornadopy import v2
from tornadopy.curves import CURVES
from tornadopy.runtime_bytecode import RuntimeBytecodeHandler

REPO = Path(__file__).resolve().parents[1]
IHASHER = str(REPO / "contracts" / "interfaces" / "IHasher.vyi")

# The contracts import each other relatively; the test harnesses import them as
# `contracts.*`, relative to the repo root.
os.chdir(REPO)
boa.interpret.set_search_paths([str(REPO)])

ALL_CURVES = sorted(CURVES)


def deploy_hasher(bytecode_json):
    return RuntimeBytecodeHandler(str(bytecode_json), interface_path=IHASHER).deploy()


@pytest.fixture(scope="session")
def legacy_hasher():
    return deploy_hasher(REPO / "contracts" / "legacy" / "MiMCSponge_bytecode.json")


@pytest.fixture(scope="session", params=ALL_CURVES)
def curve(request):
    return request.param


@pytest.fixture(scope="session")
def v2_hasher(curve):
    return deploy_hasher(v2.hasher_bytecode_path(curve))


@pytest.fixture(scope="session")
def build_dir(tmp_path_factory):
    """A private TORNADO_BUILD_DIR for the session, so tests never touch build/circuits."""
    path = tmp_path_factory.mktemp("build")
    old = os.environ.get("TORNADO_BUILD_DIR")
    os.environ["TORNADO_BUILD_DIR"] = str(path)
    yield path
    if old is None:
        os.environ.pop("TORNADO_BUILD_DIR", None)
    else:
        os.environ["TORNADO_BUILD_DIR"] = old


@pytest.fixture(scope="session")
def keys(curve, build_dir):
    """(ProvingKey, VerifyingKey) of a fresh single-party setup for ``curve`` (once per session)."""
    from tornadopy import trusted_setup

    trusted_setup.run_setup(curve, quiet=True)
    return trusted_setup.load_keys(curve, auto_setup=False)
