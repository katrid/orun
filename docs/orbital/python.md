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
| `(const x v)` | same as `let`; reassignment is rejected when compiling |
| `(fn name (a: int) body...)` | `def name(a): ...` |
| `(async fn ...)` | `async def ...` (see [Async functions](async.md)) |
| `(await (f))` | `await f()` |
| `(type Name member...)` | `@dataclass class Name: ...` |
| `(type Name extends Base member...)` | `@dataclass class Name(Base): ...` (see [Types and classes](classes.md#inheritance)) |
| `(class Name member...)` | `class Name(OrbitalObject): ...` |
| `(class Name extends Base member...)` | `class Name(Base): ...` (see [Types and classes](classes.md#inheritance)) |
| `(fn ...)` inside a type or class | method, with an implicit `self` |
| `(static fn ...)` inside a type or class | `@staticmethod` |
| `(let x: T v)` inside a type | dataclass field `x = v` |
| `(let x: T v)` inside a class | `x = v`, accepted by the constructor |
| `(let x: T v)` inside `model` or `extend` | writable instance property with a default value |
| `(property x: T (get ...) (set ...))` | `x = property(getter, setter)` |
| `(let x v)` inside `type`, `class`, `model` or `extend` | class attribute |
| `(super.name args...)` in a method | `super().name(args...)` |
| `(set self.x v)` | `self.x = v` |
| `(if c a b)` in a function body | `if c: a` / `else: b` |
| `(while c body...)` | `while c: ...` |
| `(for (a in xs) (b in ys) body...)` | nested `for` loops, `a` outermost |
| `(with (m as x n) body...)` | `with m as x, n: ...` |
| `(async with (m as x) body...)` | `async with m as x: ...` (see [Context managers](context-managers.md)) |
| `(in value container)` | `value in container` |
| `(return v)` | `return v` |
| `(@name)` | `@name` |
| `(@name args...)` | `@name(args...)` |

Type annotations, return types and property metadata (`:label ...`) are Orbital information and are not emitted. A function returns a value only through `return`. Accessors (`get`/`set`) and lambdas return their last expression.

### Types and classes

A compiled `type` is a standard Python dataclass. Each `let` with a type is a field:

```lisp
(type Money
    (let amount: decimal 0)
    (let currency: string "BRL")
    (fn double ()
        (set self.amount (* self.amount 2))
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
TypeError: Money.__init__() got an unexpected keyword argument 'price'
```

The usual dataclass rules apply:

- Instances are compared by value and are not hashable.
- Arguments can also be positional, in the order of the fields.
- Properties and `let` members without a type are not fields, so the constructor does not accept them.
- An unhashable default value, such as a list or an instance of another `type`, raises `ValueError` when the module is imported. Use `null` and set it later.

`class` accepts the same members and compiles to a regular class based on `orun.orbital.runtime.OrbitalObject`. Its constructor takes keyword arguments only, including properties that have a `set` accessor. Instances are compared by identity and are hashable.

`property` requires a `get` or `set` accessor. Without `set`, it is read-only.

## Extending a registered model

Import the file after Orun registers the target model. Each top-level `extend` applies its members to the existing model class in source order. Python callers keep using that class.

```lisp
(extend res-partner
    (field credit-limit: (decimal 15 2) 0 :label "Credit limit")
    (fn has-credit (): bool
        (return (> self.credit-limit 0))))
```

Both `extend res-partner` and `extend #res-partner` look up `res-partner` first, then try `res.partner`. To select the dotted name explicitly, write `(extend #res.partner ...)`. The prefix distinguishes a dotted registry name from a member path.

A custom `compile_module(resolve_reference=...)` callback can supply an expression for the target or a field's related model. It must evaluate to a registered model class.

The compiler emits a Python class with `helper=True` that adds `credit_limit` and `has_credit()` to the registered model. An attempt to override a method on that model or any ancestor raises `OrbitalCompileError`. See [Orbital models](models.md) for the equivalent Python class, compiler diagnostics and field options.

## The module namespace

An imported module runs in the Orbital runtime namespace, the same one used to evaluate expressions:

- Orbital builtins (`round`, `sum`, `max`, ...) are available.
- Python builtins are not: `(len xs)` raises `NameError`. Orbital code reaches only what the language provides and the values passed to it.
- Python code can still set module attributes that Orbital functions then use, for example `sales.later = my_function`.

## Errors

- A syntax error raises `OrbitalSyntaxError` at import time, naming the file, line and column: `sales.orb:3:12: parameter 'a' requires a type annotation ('a: type')`.
- Forms with no Python translation yet raise `OrbitalCompileError` at import time. These include `join` queries.
- Redefining or assigning a `const` raises `OrbitalCompileError` at import time. Python code can still change the module attribute: constants are not checked at runtime.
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

## Expressions from model fields

Arithmetic (`+`, `-`, `*`, `/`) between the fields of a model class builds the same syntax tree as the Orbital source:

```python
from orun.orbital.parser import parse

Line.qty * Line.price == parse('(* Line.qty Line.price)').body[0]   # True
```

Each path keeps its model field in `target`. Numbers and strings can be used as operands and become literals.

`db_calculate` uses these expressions, compiled to SQL by `orun.db.models.sql.orbital.OrbitalSQLCompiler`:

```python
total = models.DecimalField(db_calculate=lambda cls: cls.qty * cls.price)
```

- `+` concatenates when one of the operands is text.
- `/` never truncates, as in Orbital: `1 / 4` between integer columns is `0.25`.
- Only arithmetic between fields of the same model is supported.
