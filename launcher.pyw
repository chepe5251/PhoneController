"""Lanzador de PhoneController.

Se ejecuta con `pythonw -I launcher.pyw [orden]`. El modo aislado (-I) ignora
PYTHONPATH y el directorio actual, asi que la ruta del paquete se anade aqui.
"""
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from phonecontroller.__main__ import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
