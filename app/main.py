r"""Entry point for the packaged exe and for `python app\main.py`.

`python -m hanami` uses hanami/__main__.py instead; PyInstaller cannot,
because a script it runs directly has no parent package for relative imports.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# At sign-in, the chosen apps start before Qt and Hanami's windows load, which can take a minute
# then (early.py). Standard library only up to here.
from hanami import early  # noqa: E402

early.mark('Python up')
try:
    early.start_chosen(sys.argv)
except Exception:  # noqa: BLE001 - Hanami starts them itself a moment later, and must start whatever happens here
    pass

from hanami.app import main  # noqa: E402

if __name__ == '__main__':
    sys.exit(main())
