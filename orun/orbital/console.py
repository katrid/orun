"""
Orbital console builtins (see ``docs/orbital/console.md``).

:data:`FUNCTIONS` maps each Orbital builtin name to its implementation;
:mod:`orun.orbital.runtime` binds them for compiled code.
"""
from __future__ import annotations

import sys

__all__ = ['orbital_str', 'orbital_print', 'FUNCTIONS']


def orbital_str(value) -> str:
    """Text of a value as Orbital writes it: ``true``, ``false`` and ``null``; strings without quotes."""
    if value is True:
        return 'true'
    if value is False:
        return 'false'
    if value is None:
        return 'null'
    return str(value)


def orbital_print(*values) -> None:
    """
    Orbital ``(print value...)``: writes the values separated by spaces and
    ends the line. ``(print)`` writes an empty line. Returns null.

    Output goes to the current ``sys.stdout``, so it can be redirected.
    """
    print(*(orbital_str(value) for value in values), file=sys.stdout)


#: Orbital builtin name -> implementation.
FUNCTIONS = {
    'print': orbital_print,
}
