"""
Runtime support for code compiled by :func:`orun.orbital.parser.compile_expression`.

Compiled expressions reach Orbital builtins (``round``, ``sum``, ...) and compiler
helpers (decimal literals, division) through reserved names such as
``__orbital_round__``; :func:`namespace` binds them. Evaluate compiled code with
a namespace built from it, never with unrestricted Python globals.

The implementations live in their own modules (math: :mod:`orun.orbital.math`,
console: :mod:`orun.orbital.console`).
"""
from __future__ import annotations

import builtins

from orun.orbital import console as orbital_console
from orun.orbital import math as orbital_math
from orun.orbital.parser import BUILTIN_FUNCTIONS, RUNTIME_HELPERS, builtin_python_name

__all__ = ['OrbitalObject', 'BUILTINS', 'HELPERS', 'namespace']


class OrbitalObject:
    """
    Base class of every compiled Orbital ``type``. Instances are created with
    keyword arguments naming the type's properties::

        (type Money (property amount: decimal 0) (property currency: string "BRL"))

        Money(amount=Decimal('10'))   # Money(amount=Decimal('10'), currency='BRL')
    """
    #: Property names of the type, set by the compiler.
    __orbital_properties__: tuple[str, ...] = ()

    def __init__(self, **values):
        for name, value in values.items():
            if name not in type(self).__orbital_properties__:
                raise TypeError(f'{type(self).__name__} has no property {name!r}')
            setattr(self, name, value)

    def __repr__(self):
        # Stored properties only: computed ones (Python properties) could fail or be expensive.
        cls = type(self)
        stored = [name for name in cls.__orbital_properties__ if not isinstance(getattr(cls, name, None), property)]
        values = ', '.join(f'{name}={getattr(self, name)!r}' for name in stored)
        return f'{cls.__name__}({values})'


#: Orbital builtin name -> implementation.
BUILTINS = {
    **orbital_math.FUNCTIONS,
    **orbital_console.FUNCTIONS,
}

#: Compiler helper name -> implementation.
HELPERS = {
    **orbital_math.HELPERS,
    'object': OrbitalObject,
    'property': property,
    'staticmethod': staticmethod,
}

assert BUILTINS.keys() == BUILTIN_FUNCTIONS.keys(), 'every compiler builtin needs a runtime implementation'
assert HELPERS.keys() == RUNTIME_HELPERS, 'every compiler helper needs a runtime implementation'


def namespace(**names) -> dict:
    """
    Globals for evaluating compiled Orbital code: the Orbital builtins and
    helpers, plus the given names (``self``, records, ...).

    No Python builtins are exposed. The only entry in ``__builtins__`` is
    ``__build_class__``, which Python's ``class`` statement needs to create
    compiled types; Orbital code cannot name it.
    """
    result = {
        '__builtins__': {'__build_class__': builtins.__build_class__},
        '__name__': '__orbital__',  # class bodies read it to set __module__
    }
    result.update(names)
    for name, func in (*BUILTINS.items(), *HELPERS.items()):
        result[builtin_python_name(name)] = func
    return result
