"""
Runtime support for code compiled by :func:`orun.orbital.parser.compile_expression`.

Compiled expressions reach Orbital builtins (``round``, ``sum``, ...) and compiler
helpers (decimal literals, division) through reserved names such as
``__orbital_round__``; :func:`namespace` binds them. Evaluate compiled code with
a namespace built from it, never with unrestricted Python globals.

The implementations live in their own modules (math: :mod:`orun.orbital.math`).
"""
from __future__ import annotations

from orun.orbital import math as orbital_math
from orun.orbital.parser import BUILTIN_FUNCTIONS, RUNTIME_HELPERS, builtin_python_name

__all__ = ['BUILTINS', 'HELPERS', 'namespace']

#: Orbital builtin name -> implementation.
BUILTINS = {
    **orbital_math.FUNCTIONS,
}

#: Compiler helper name -> implementation.
HELPERS = {
    **orbital_math.HELPERS,
}

assert BUILTINS.keys() == BUILTIN_FUNCTIONS.keys(), 'every compiler builtin needs a runtime implementation'
assert HELPERS.keys() == RUNTIME_HELPERS, 'every compiler helper needs a runtime implementation'


def namespace(**names) -> dict:
    """
    Globals for evaluating compiled Orbital code: the Orbital builtins and
    helpers, no Python builtins, plus the given names (``self``, records, ...).
    """
    result = {'__builtins__': {}}
    result.update(names)
    for name, func in (*BUILTINS.items(), *HELPERS.items()):
        result[builtin_python_name(name)] = func
    return result
