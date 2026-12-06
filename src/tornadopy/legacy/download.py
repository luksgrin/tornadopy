"""Download the withdrawal circuit + proving/verification keys.

Fetches the compiled circuit and trusted-setup keys from the latest ``tornado-core``
GitHub release into ``build/circuits`` — the artifacts groth16py needs to prove/verify.
"""
from pathlib import Path

import requests

_ROOT = Path(__file__).resolve().parents[2]
_CIRCUITS_PATH = _ROOT / "build" / "circuits"
_FILES = {
    "withdraw.json",
    "withdraw_proving_key.bin",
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

    for asset in assets:
        if asset["name"] in _FILES:
            print(f"Downloading {asset['name']} ...")
            _download_file(asset["browser_download_url"], _CIRCUITS_PATH / asset["name"])


if __name__ == "__main__":
    main()
