# Orbital — Math

**Framework:** Orbe
**Status:** Implemented in the Python backend: compiler in `orun/orbital/parser.py`, builtins in `orun/orbital/math.py`, bound by `orun/orbital/runtime.py`.

This page describes how Orbital numbers behave at runtime and documents the math builtins. The syntax of numbers and operators is defined in the [grammar](grammar.md).

## Numbers

Orbital has two kinds of number:

| Literal | Runtime value | Example |
| --- | --- | --- |
| `integer` | Python `int` | `42` → `42` |
| `decimal` | exact `decimal.Decimal` | `12.50` → `Decimal('12.50')` |

Fractional numbers are exact decimals by default, never binary floats. This matches PostgreSQL `numeric` and Orbe's `DecimalField`, so a calculation gives the same result in Orbital as in the database:

```lisp
(= (+ 0.1 0.2) 0.3)          ; true
(* self->total 0.05)         ; total is a DecimalField: stays Decimal
```

A decimal literal keeps its written scale: `12.50` has two decimal places.

### Division

`/` never produces a float. Dividing two integers gives a decimal:

```lisp
(/ 1 4)        ; 0.25
(/ 10 2)       ; 5
(/ 0.2 3)      ; 0.06666666666666666666666666667
```

Results carry up to 28 significant digits. PostgreSQL displays `numeric` division with a different number of places (`select 0.2/3` gives `0.06666666666666666667`), so use [`round`](#round) to fix the scale of a value you store, compare or display.

Integer division differs from SQL: PostgreSQL truncates `1/4` between integer columns to `0`, while Orbital gives `0.25`.

Dividing by zero raises an error.

## Builtins

Builtins are part of the language and are always available. A module cannot redefine them, and a local variable with the same name does not replace a builtin in call position.

| Builtin | Description | Returns |
| --- | --- | --- |
| [`round`](#round) | Rounds to a number of decimal places | `decimal` |
| [`max`](#max-and-min) | Largest value | the value, or `null` |
| [`min`](#max-and-min) | Smallest value | the value, or `null` |
| [`count`](#count) | Number of non-null items | `int` |
| [`sum`](#sum) | Total of the numbers | `int` or `decimal`, or `null` |
| [`avg`](#avg) | Mean of the numbers | `decimal`, or `null` |

Builtins take positional arguments only. A named argument, or the wrong number of arguments, is a compile error.

### round

Rounds a number to a given number of decimal places.

```ebnf
round-call = "(", "round", expression, [ expression ], ")" ;
```

```lisp
(round value)
(round value digits)
```

| Argument | Type | Description |
| --- | --- | --- |
| `value` | number | The number to round. |
| `digits` | `int`, optional | Decimal places to keep. Defaults to `0`. A negative value rounds to the left of the decimal point. |

**Returns** a `decimal` with exactly `digits` decimal places (none when `digits` is zero or negative).

#### Rounding rule

`round` rounds half away from zero, the same as PostgreSQL's `round(numeric, int)`:

| Expression | Result |
| --- | --- |
| `(round 2.5)` | `3` |
| `(round -2.5)` | `-3` |
| `(round 2.4)` | `2` |
| `(round 2.675 2)` | `2.68` |
| `(round 1.005 2)` | `1.01` |
| `(round -0.4)` | `0` |

This is not Python's `round`, which rounds halves to the nearest even digit and works on the binary value of a float. Python gives `round(2.5) == 2` and `round(2.675, 2) == 2.67`.

#### Scale

The result always has the requested number of decimal places, padding with zeros when needed:

```lisp
(round 1.5 3)        ; 1.500
(round 0.004 2)      ; 0.00
(round 7)            ; 7
```

#### Negative digits

```lisp
(round 1234.5 -2)    ; 1200
(round 1250 -2)      ; 1300
(round -1250 -2)     ; -1300
```

#### Examples

```lisp
(let line-total (round (* quantity price) 2))

(let commission (round (* self->total 0.05) 2))

(fn average-price (total: decimal quantity: int): decimal
    (return (round (/ total quantity) 2)))
```

#### Rules and errors

- `round` takes one or two positional arguments; named arguments are a compile error.
- `value` must be a number. Booleans and strings raise a type error.
- `digits` must be an integer between `-1000` and `1000`.
- Zero results are never negative: `(round -0.4)` is `0`, not `-0`.
- A float supplied by the host application is rounded from the digits it displays (`2.675`), not from its binary approximation. The result is still a decimal.
- `NaN` and infinite values are returned unchanged.

## Aggregates

`count`, `sum`, `avg`, `max` and `min` summarize a collection: a list, the result of [`collect`](grammar.md#12-iteration-and-collections), or a set of records.

They treat `null` the way the PostgreSQL aggregates of the same name do:

- `null` items are skipped.
- `sum`, `avg`, `max` and `min` return `null` when the collection is empty or holds only `null`.
- `count` returns `0` for an empty collection.

```lisp
(sum amounts)                ; null when amounts is empty, not 0
(count amounts)              ; 0 when amounts is empty
```

When an empty collection should count as zero, test it first:

```lisp
(let total (sum amounts))
(if (= total null) 0 total)
```

A string is not a collection: `(sum "abc")` is a type error.

### count

Counts the non-null items of a collection.

```ebnf
count-call = "(", "count", expression, ")" ;
```

```lisp
(count collection)
```

**Returns** an `int`.

```lisp
(count lines)                                         ; every line
(count (collect (l in lines) (when (> l->total 0)) l)) ; lines with a positive total
```

| Items | Result |
| --- | --- |
| `1, null, 3` | `2` |
| *(empty)* | `0` |

### sum

Adds the non-null numbers of a collection.

```ebnf
sum-call = "(", "sum", expression, ")" ;
```

```lisp
(sum collection)
```

**Returns** an `int` when every item is an integer, otherwise a `decimal`. Returns `null` when there is nothing to add.

```lisp
(let total (sum (collect (l in lines) l->total)))
(let amount (sum (collect (l in lines) (* l->quantity l->price))))
```

| Items | Result |
| --- | --- |
| `1, 2, 3` | `6` |
| `1, 2.5, null` | `3.5` |
| `0.1, 0.2` | `0.3` |
| *(empty)* | `null` |

Items must be numbers; booleans and strings raise a type error. For adding a fixed set of values, use `(+ a b c)`.

### avg

Computes the mean of the non-null numbers of a collection.

```ebnf
avg-call = "(", "avg", expression, ")" ;
```

```lisp
(avg collection)
```

**Returns** a `decimal`, even when every item is an integer. Returns `null` when there is nothing to average.

`null` items are left out of both the total and the count:

| Items | Result |
| --- | --- |
| `1, 2` | `1.5` |
| `1, null, 2` | `1.5` |
| *(empty)* | `null` |

The result carries up to 28 significant digits; round it before storing or displaying:

```lisp
(round (avg (collect (l in lines) l->price)) 2)
```

PostgreSQL displays `avg` with a different number of places (`1.5000000000000000`); the values are equal.

### max and min

Return the largest or smallest value.

```ebnf
max-call = "(", "max", expression, { expression }, ")" ;
min-call = "(", "min", expression, { expression }, ")" ;
```

With one argument, `max` and `min` look inside a collection. With several arguments they compare the arguments themselves, like PostgreSQL's `greatest` and `least`:

```lisp
(max collection)
(max a b c)
(min collection)
(min a b c)
```

**Returns** the value itself, with its own type, or `null` when there is no non-null value.

```lisp
(max (collect (l in lines) l->total))     ; highest line total
(min 1 5 3)                               ; 1
(max discount 0)                          ; never negative
(max a null)                              ; a
```

| Call | Result |
| --- | --- |
| `(max 3 9 1)` | `9` |
| `(min 3 9 1)` | `1` |
| `(max null null)` | `null` |
| `(max xs)`, with `xs` empty | `null` |

Values must be comparable with each other: numbers with numbers, strings with strings, dates with dates. Mixing kinds, such as a number and a string, raises a type error. A single argument that is not a collection, such as `(max 5)`, is also a type error.

## Python backend

`compile_expression` compiles math to reserved runtime names that Orbital code cannot write:

| Orbital | Python |
| --- | --- |
| `12.50` | `__orbital_decimal__('12.50')` |
| `(/ a b)` | `__orbital_divide__(a, b)` |
| `(round x 2)` | `__orbital_round__(x, 2)` |
| `(sum xs)`, `(max a b)`, ... | `__orbital_sum__(xs)`, `__orbital_max__(a, b)`, ... |

Evaluate compiled code with `orun.orbital.runtime.namespace()`, which binds these names and exposes no Python builtins:

```python
from decimal import Decimal

from orun.orbital.parser import compile_expression
from orun.orbital.runtime import namespace

code = compile(compile_expression('(round (* quantity price) 2)'), '<orbital>', 'eval')
eval(code, namespace(quantity=3, price=Decimal('19.99')))   # Decimal('59.97')
```

Without that namespace, a compiled call to `round` fails with `NameError` instead of falling back to Python's `round`.
