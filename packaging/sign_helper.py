"""CI check for the phone app: sign the unsigned build exactly as a household's Life OS does (lifeos/apksign.py), with a
throwaway key, so `apksigner verify` can prove the signature Android will see is right.
    python packaging/sign_helper.py <unsigned.apk> <signed.apk>
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lifeos import apksign  # noqa: E402


def main() -> int:
    src, dst = Path(sys.argv[1]), Path(sys.argv[2])
    with tempfile.TemporaryDirectory() as tmp:
        key, cert = apksign.household_key(Path(tmp))
        dst.write_bytes(apksign.sign(src.read_bytes(), key, cert))
    print(f"signed {dst}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
