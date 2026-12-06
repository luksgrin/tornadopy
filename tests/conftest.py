import os
from pathlib import Path

import boa
import boa.interpret
import pytest

from script.runtime_bytecode_handler import RuntimeBytecodeHandler
from tornadopy import v2
from tornadopy.curves import CURVES

REPO = Path(__file__).resolve().parents[1]
IHASHER = str(REPO / "contracts" / "interfaces" / "IHasher.vyi")

# Contracts import each other relative to the repo root (v2 + test harnesses)
# and relative to contracts/ (legacy modules), as moccasin does.
os.chdir(REPO)
boa.interpret.set_search_paths([str(REPO), str(REPO / "contracts")])

ALL_CURVES = sorted(CURVES)


def deploy_hasher(bytecode_json):
    return RuntimeBytecodeHandler(str(bytecode_json), interface_path=IHASHER).deploy()


@pytest.fixture(scope="session")
def legacy_hasher():
    return deploy_hasher(REPO / "contracts" / "MiMCSponge_bytecode.json")


@pytest.fixture(scope="session", params=ALL_CURVES)
def curve(request):
    return request.param


@pytest.fixture(scope="session")
def v2_hasher(curve):
    return deploy_hasher(v2.hasher_bytecode_path(curve))
