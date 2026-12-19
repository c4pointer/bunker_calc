"""Print the Android versionCode for the current (or a given) version.

Usage: python tools/version_code.py [VERSION]
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bunkercalc import __version__  # noqa: E402
from bunkercalc.services.updater import version_code  # noqa: E402

if __name__ == "__main__":
    print(version_code(sys.argv[1] if len(sys.argv) > 1 else __version__))
