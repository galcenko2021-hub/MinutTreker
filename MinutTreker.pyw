"""Запуск MinutTreker без консольного окна: pythonw MinutTreker.pyw [--tray]"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from minuttreker.app import main  # noqa: E402

sys.exit(main())
