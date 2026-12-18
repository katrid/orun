# Orbital — Using Orbital from Python

**Framework:** Orbe
**Status:** Implemented in `orun/orbital/importer.py` and `orun/orbital/compiler.py`. Model declarations are not supported yet.

Python code can import `.orb` files like Python modules, and call the functions and types they define.

## Importing `.orb` files

Install the import hook once, then import as usual:

```python
import orun.orbital.importer
orun.orbital.importer.install()

import sales                      # finds sales.orb on sys.path
from shop import orders           # shop/orders.orb inside a package
```

```lisp
; sales.orb
(let tax-rate 0.10)

(fn calculate-total (quantity: int price: decimal): decimal
    (return (round (* quantity price) 2)))
```

```python
>>> sales.calculate_total(10, Decimal('25.50'))
Decimal('255.00')
>>> sales.tax_rate
Decimal('0.10')
```

How modules are found:

- `.orb` files are found like `.py` files: in `sys.path` order, inside packages, and as a package's `__init__.orb`.
- In the same directory, a `.py` file (or a compiled extension) wins over an `.orb` file with the same name.
- Module names must be valid Python identifiers, so name files in snake_case: `sale_orders.orb`, not `sale-orders.orb`.
- `orun.orbital.importer.uninstall()` removes the hook. Modules already imported stay loaded.
- `importlib.reload()` recompiles a changed file.

Each import parses and compiles the source; no bytecode is cached.

## Names

Orbital names become Python names with `python_name`: hyphens become underscores and Python keywords get a trailing underscore.

| Orbital | Python |
| --- | --- |
| `calculate-total` | `calculate_total` |
| `tax-rate` | `tax_rate` |
| `Money` | `Money` |
| `from` | `from_` |

## What a module becomes

| Orbital | Python |
| --- | --- |
| `(let x v)` at the top level | module variable `x = v` |
| `(fn name (a: int) body...)` | `def name(a): ...` |
| `(async fn ...)` | `async def ...` |
| `(type Name member...)` | `class Name(OrbitalObject): ...` |
| `(fn ...)` inside a type | method, with an implicit `self` |
| `(static fn ...)` inside a type | `@staticmethod` |
| `(property x: T init)` | class attribute `x = init` |
| `(property x: T (get ...) (set ...))` | `x = property(getter, setter)` |
| `(let x v)` inside a type | class attribute |
| `(set self->x v)` | `self.x = v` |
| `(if c a b)` in a function body | `if c: a` / `else: b` |
| `(while c body...)` | `while c: ...` |
| `(for (a in xs) (b in ys) body...)` | nested `for` loops, `a` outermost |
| `(return v)` | `return v` |
| `(@name)` | `@name` |
| `(@name args...)` | `@name(args...)` |

Type annotations, return types and property metadata (`:label ...`) are Orbital information and are not emitted. A function returns a value only through `return`. Accessors (`get`/`set`) and lambdas return their last expression.

### Types

A compiled `type` is a Python class based on `orun.orbital.runtime.OrbitalObject`. Create instances with keyword arguments naming its properties:

```lisp
(type Money
    (property amount: decimal 0)
    (property currency: string "BRL")
    (fn double ()
        (set self->amount (* self->amount 2))
        (return self)))
```

```python
>>> from money import Money
>>> m = Money(amount=Decimal('10'))
>>> m
Money(amount=Decimal('10'), currency='BRL')
>>> m.double().amount
Decimal('20')
>>> Money(price=1)
TypeError: Money has no property 'price'
```

A property without an initializer starts as `None`. A computed property without a `set` accessor is read-only.

## The module namespace

An imported module runs in the Orbital runtime namespace, the same one used to evaluate expressions:

- Orbital builtins (`round`, `sum`, `max`, ...) are available.
- Python builtins are not: `(len xs)` raises `NameError`. Orbital code reaches only what the language provides and the values passed to it.
- Python code can still set module attributes that Orbital functions then use, for example `sales.later = my_function`.

## Errors

- A syntax error raises `OrbitalSyntaxError` at import time, naming the file, line and column: `sales.orb:3:12: parameter 'a' requires a type annotation ('a: type')`.
- Forms with no Python translation yet raise `OrbitalCompileError` at import time. That includes `model`/`extend`, which need the ORM compiler, and `join` queries.
- Runtime tracebacks point at the `.orb` file and show its source lines.

## Compiling without importing

`orun.orbital.compiler.compile_module(source, filename)` returns the Python `ast.Module` for a program:

```python
import ast
from orun.orbital.compiler import compile_module
from orun.orbital.runtime import namespace

tree = compile_module('(fn add (a: int b: int): int (return (+ a b)))', 'add.orb')
ast.unparse(tree)                 # 'def add(a, b):\n    return a + b'

env = namespace()
exec(compile(tree, 'add.orb', 'exec'), env)
env['add'](1, 2)                  # 3
```
