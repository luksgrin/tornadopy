"""Download the circuit + proving/verification keys, ported from scripts/downloadKeys.js.

Fetches the withdrawal circuit and keys from the latest ``tornado-core`` GitHub
release into ``build/circuits``.
"""
from pathlib import Path

import requests

_ROOT = Path(__file__).resolve().parents[2]
_CIRCUITS_PATH = _ROOT / "build" / "circuits"
_CONTRACTS_PATH = _ROOT / "build" / "contracts"
_FILES = {
    "withdraw.json",
    "withdraw_proving_key.bin",
    "Verifier.sol",
    "withdraw_verification_key.json",
}
_RELEASE_API = "https://api.github.com/repos/tornadocash/tornado-core/releases/latest"


def _download_file(url, path):
    with requests.get(url, stream=True) as resp:
        resp.raise_for_status()
        with open(path, "wb") as fh:
            for chunk in resp.iter_content(chunk_size=8192):
                fh.write(chunk)


def main():
    release = requests.get(_RELEASE_API)
    release.raise_for_status()
    assets = release.json().get("assets", [])

    _CIRCUITS_PATH.mkdir(parents=True, exist_ok=True)
    _CONTRACTS_PATH.mkdir(parents=True, exist_ok=True)

    for asset in assets:
        if asset["name"] in _FILES:
            print(f"Downloading {asset['name']} ...")
            _download_file(asset["browser_download_url"], _CIRCUITS_PATH / asset["name"])


if __name__ == "__main__":
    main()
