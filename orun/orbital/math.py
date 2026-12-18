"""
Orbital math builtins (see ``docs/orbital/math.md``).

Numbers: fractional values are exact :class:`~decimal.Decimal` by default,
matching PostgreSQL ``numeric`` and Orun's ``DecimalField``; integers stay
``int``. No function here returns a binary float.

:data:`FUNCTIONS` maps each Orbital builtin name to its implementation;
:data:`HELPERS` holds what the compiler emits for literals and operators.
:mod:`orun.orbital.runtime` binds both for compiled code.
"""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Context, Decimal

__all__ = ['orbital_round', 'orbital_max', 'orbital_min', 'orbital_count', 'orbital_sum', 'orbital_avg',
           'orbital_divide', 'FUNCTIONS', 'HELPERS']

_MAX_ROUND_DIGITS = 1000


def _to_decimal(value, what: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise TypeError(f'{what} expects a number, got {type(value).__name__}')
    # A float is taken as the digits it displays (2.675), not its binary value (2.67499...).
    return Decimal(repr(value)) if isinstance(value, float) else Decimal(value)


# -- rounding -------------------------------------------------------------------

def orbital_round(value, digits: int = 0) -> Decimal:
    """
    Orbital ``(round value [digits])``.

    Rounds half away from zero and returns a ``Decimal`` with exactly ``digits``
    decimal places, like PostgreSQL's ``round(numeric, int)``::

        (round 2.5)          ; Decimal('3')
        (round 2.675 2)      ; Decimal('2.68')
        (round (/ 0.2 3) 2)  ; Decimal('0.07')
        (round 1.5 3)        ; Decimal('1.500')
        (round 1250 -2)      ; Decimal('1300')

    Negative ``digits`` round to the left of the decimal point. ``int`` and
    ``float`` arguments are accepted and converted; NaN and infinities are
    returned unchanged (as Decimal).
    """
    if isinstance(digits, bool) or not isinstance(digits, int):
        raise TypeError(f'round digits must be an integer, got {type(digits).__name__}')
    if abs(digits) > _MAX_ROUND_DIGITS:
        raise ValueError(f'round digits must be between -{_MAX_ROUND_DIGITS} and {_MAX_ROUND_DIGITS}')
    number = _to_decimal(value, 'round')
    if not number.is_finite():
        return number
    # Enough precision for every digit of the result, whatever the magnitude.
    context = Context(prec=max(1, number.adjusted() + max(digits, 0) + 2), rounding=ROUND_HALF_UP)
    rounded = number.quantize(Decimal(1).scaleb(-digits), context=context)
    if digits < 0:  # show 1300, not 1.3E+3
        rounded = rounded.quantize(Decimal(1), context=context)
    return rounded.copy_abs() if rounded.is_zero() else rounded  # PostgreSQL has no negative zero


# -- division ---------------------------------------------------------------------

def orbital_divide(left, right):
    """
    Orbital ``/``. Python's ``int / int`` is a float, so integer operands are
    divided as decimals: ``(/ 1 4)`` is ``Decimal('0.25')``. Other operands use
    Python division (``Decimal / int`` stays Decimal). Precision follows the
    active decimal context (28 significant digits by default).
    """
    if (isinstance(left, int) and not isinstance(left, bool)
            and isinstance(right, int) and not isinstance(right, bool)):
        return Decimal(left) / Decimal(right)
    return left / right


# -- aggregates -------------------------------------------------------------------
# Like the PostgreSQL aggregates of the same name, these skip null (None)
# values; sum, avg, max and min of an empty (or all-null) collection are null,
# and count of one is 0.

def _non_null(collection, what: str) -> list:
    if isinstance(collection, (str, bytes)):
        raise TypeError(f'{what} expects a collection, got {type(collection).__name__}')
    try:
        return [value for value in collection if value is not None]
    except TypeError:
        raise TypeError(f'{what} expects a collection, got {type(collection).__name__}') from None


def _numbers(collection, what: str) -> list:
    # int stays int; float becomes Decimal from its displayed digits, as in round.
    return [value if isinstance(value, int) and not isinstance(value, bool) else _to_decimal(value, what)
            for value in _non_null(collection, what)]


def orbital_count(collection) -> int:
    """Orbital ``(count collection)``: the number of non-null items."""
    return len(_non_null(collection, 'count'))


def orbital_sum(collection):
    """
    Orbital ``(sum collection)``: the total of the non-null numbers.
    All integers give an ``int``; otherwise a ``Decimal``. Null when there is nothing to add.
    """
    values = _numbers(collection, 'sum')
    return sum(values) if values else None


def orbital_avg(collection):
    """Orbital ``(avg collection)``: the mean of the non-null numbers as a ``Decimal``, or null."""
    values = _numbers(collection, 'avg')
    return Decimal(sum(values)) / len(values) if values else None


def _extreme(args: tuple, what: str, pick):
    # One argument: a collection. Several: the values themselves (like GREATEST / LEAST).
    values = _non_null(args[0], what) if len(args) == 1 else [value for value in args if value is not None]
    return pick(values) if values else None


def orbital_max(*args):
    """Orbital ``(max collection)`` or ``(max a b ...)``: the largest non-null value, or null."""
    return _extreme(args, 'max', max)


def orbital_min(*args):
    """Orbital ``(min collection)`` or ``(min a b ...)``: the smallest non-null value, or null."""
    return _extreme(args, 'min', min)


# -- registration -----------------------------------------------------------------

#: Orbital builtin name -> implementation.
FUNCTIONS = {
    'round': orbital_round,
    'max': orbital_max,
    'min': orbital_min,
    'count': orbital_count,
    'sum': orbital_sum,
    'avg': orbital_avg,
}

#: Compiler helper name -> implementation (decimal literals and the ``/`` operator).
HELPERS = {
    'decimal': Decimal,
    'divide': orbital_divide,
}
