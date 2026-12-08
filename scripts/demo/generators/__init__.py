"""Demo generators, one module per table. Importing this package registers them all.

Every module in this folder is imported automatically, so adding a generator for
a new collector is one new file here, with no list to edit (and no merge
conflict between collectors built in parallel).
"""
from __future__ import annotations

import importlib
import pkgutil

for _mod in sorted(pkgutil.iter_modules(__path__), key=lambda m: m.name):
    importlib.import_module(f"{__name__}.{_mod.name}")
