"""
Import ``.orb`` files from Python.

    import orun.orbital.importer
    orun.orbital.importer.install()

    import sales                 # finds sales.orb on sys.path
    sales.calculate_total(10, Decimal('25.50'))

After :func:`install`, an ``.orb`` file is found like a ``.py`` file: by
``sys.path`` order, inside packages, and as a package's ``__init__.orb``. In the
same directory, ``.py`` (and compiled extensions) take precedence over ``.orb``.
Module names must be valid Python identifiers, so name files in snake_case
(``sale_order.orb``); the names they define are converted with
:func:`orun.orbital.parser.python_name` (``calculate-total`` -> ``calculate_total``).

Each import parses and compiles the source; no bytecode is cached. The module
runs in an :func:`orun.orbital.runtime.namespace`: Orbital builtins are
available, Python builtins are not.
"""
from __future__ import annotations

import importlib.abc
import importlib.machinery
import os
import sys

from orun.orbital.compiler import compile_module
from orun.orbital.runtime import namespace

__all__ = ['SUFFIX', 'OrbitalLoader', 'install', 'uninstall', 'is_installed']

SUFFIX = '.orb'


class OrbitalLoader(importlib.abc.FileLoader):
    """Loads an ``.orb`` file: parse, compile to a Python module, execute."""

    def is_package(self, fullname: str) -> bool:
        return os.path.splitext(os.path.basename(self.get_filename(fullname)))[0] == '__init__'

    def get_source(self, fullname: str) -> str:
        # Also lets tracebacks and inspect show the Orbital source lines.
        return self.get_data(self.get_filename(fullname)).decode('utf-8-sig')

    def get_code(self, fullname: str):
        path = self.get_filename(fullname)
        tree = compile_module(self.get_source(fullname), path)
        return compile(tree, path, 'exec', dont_inherit=True)

    def exec_module(self, module):
        code = self.get_code(module.__name__)
        # Add the runtime names without replacing the module's own (__name__, __file__, ...).
        for name, value in namespace().items():
            module.__dict__.setdefault(name, value)
        exec(code, module.__dict__)


def _file_finder_hook():
    """A FileFinder path hook knowing Python's file types plus ``.orb``, which comes last."""
    return importlib.machinery.FileFinder.path_hook(
        (importlib.machinery.ExtensionFileLoader, importlib.machinery.EXTENSION_SUFFIXES),
        (importlib.machinery.SourceFileLoader, importlib.machinery.SOURCE_SUFFIXES),
        (importlib.machinery.SourcelessFileLoader, importlib.machinery.BYTECODE_SUFFIXES),
        (OrbitalLoader, [SUFFIX]),
    )


_hook = None


def is_installed() -> bool:
    return _hook is not None and _hook in sys.path_hooks


def install():
    """Make ``.orb`` files importable. Calling it again does nothing."""
    global _hook
    if is_installed():
        return
    _hook = _file_finder_hook()
    # Before the default FileFinder hook, so directories get a finder that knows .orb.
    sys.path_hooks.insert(0, _hook)
    _reset_finders()


def uninstall():
    """Undo :func:`install`. Modules already imported stay loaded."""
    global _hook
    if not is_installed():
        return
    sys.path_hooks.remove(_hook)
    _hook = None
    _reset_finders()


def _reset_finders():
    # Directories already seen keep their cached finder; drop the cache so the
    # change applies to them too, and to packages' __path__ entries.
    sys.path_importer_cache.clear()
    importlib.invalidate_caches()
