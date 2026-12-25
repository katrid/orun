# Orbital

**Framework:** Orbe
**Source extension:** `.orb`
**Implementation:** `orun/orbital/`

Orbital is a small, Lisp-inspired language for writing the business logic of Orbe applications: models, calculations, validations and operations on records. Programs are S-expressions with optional type annotations, compiled to Python and run inside Orun, so Orbital code and Python code call each other directly.

```lisp
(model sale-order
    (field customer: #res-partner)
    (field total: (decimal 15 2) 0)
    (field state: string "draft")

    (@transaction)
    (fn approve ()
        (set self.state "approved"))

    (fn requires-approval (): bool
        (return (> self.total 1000))))
```

## Design goals

- **Small, regular syntax.** Every construct is a list `(head args...)`. There are no precedence rules and no statement/expression split in the source.
- **Business-first.** Models, fields, transactions, events and queries are first-class forms, not library calls.
- **Exact numbers.** Fractional numbers are `Decimal` by default, never binary floats, so results match PostgreSQL `numeric` and Orbe's `DecimalField`.
- **Python-native.** Orbital compiles to Python AST. `.orb` files import like `.py` files, and compiled types are ordinary Python classes.
- **Restricted by default.** Orbital code reaches only the language builtins and the values passed to it; Python builtins and internals are not in scope.
- **Extensible without forking the parser.** Modules add their own forms through a registry. The core language is itself one such extension.

## Architecture

Orbital is processed in three levels:

```text
source (.orb) → Reader → Semantic AST → Python AST → Orun runtime
```

1. **Reader** — recognizes atoms (literals, symbols, `#references`, `@decorators`, `:keywords`, operators) and balanced lists, with source spans. It knows nothing about models or business forms.
2. **Parser / semantic layer** (`parser.py`) — dispatches each list form through a **form registry** to the handler that owns its head, and builds typed AST nodes. Unknown heads are ordinary calls.
3. **Compiler and runtime** (`compiler.py`, `runtime.py`) — translate the AST to a Python module and execute it in a restricted namespace that exposes the Orbital builtins (`math.py`, `console.py`).

| Module | Role |
| --- | --- |
| `parser.py` | Reader, core forms, form registry, `Extension` API |
| `models.py` | `model`, `extend`, `field` and `join` (the ORM extension) |
| `orm.py` | Model lookup, field construction and application of `extend` |
| `constants.py` | Compile-time check that a `const` is never reassigned |
| `compiler.py` | `compile_module()`: Orbital program → Python `ast.Module` |
| `importer.py` | Import hook so `.orb` files import like Python modules |
| `runtime.py` | `OrbitalObject`, the base of every `class`, and the runtime namespace |
| `math.py`, `console.py` | Builtins: `round`, `max`, `min`, `count`, `sum`, `avg`, `print` |

## Language tour

### Atoms

```lisp
42  -12  12.50                ; int, int, exact decimal
"Cliente"  'it\'s'            ; strings, either quote
true  false  null
customer-name                 ; kebab-case identifier
self.customer.name            ; member access with '.'
#res-partner                  ; reference to a registered model
:label                        ; keyword (named argument)
; comment to end of line
```

Hyphens are part of names (`credit-limit`); subtraction is the standalone operator `(- a b)`.

### Variables, operators and control flow

```lisp
(const tax-rate: decimal 0.10) ; cannot be reassigned
(let quantity: int 10)
(let total (* quantity 25.50))
(set total (+ total 1))

(if (and active (> total limit))
    (return "approval-required")
    (return "approved"))

(while (< i 10) (set i (+ i 1)))

(for (item in items)
    (set total (+ total item.total)))

(let totals
    (collect (item in items)
        (when (> item.total 0))
        item.total))
```

Operators are prefix: `+ - * / %`, `= != < <= > >=`, `and or not`, `in`. `=` compares; `set` assigns. Reassigning a `const` is a compile error (see [grammar.md](grammar.md) §6). `/` never yields a float: `(/ 1 4)` is `0.25`.

### Functions and lambdas

```lisp
(fn calculate-discount (total: decimal rate: decimal = 0.10): decimal
    (return (* total rate)))

(async fn find-partner (id: int): #res-partner
    (return (await (Partner.get id))))

(=> (x: int) (* x 2))
```

Parameters are always typed. Functions return values through `return`; lambdas return their last expression. `await` is valid only inside an `async fn`; see [Async functions](async.md).

### Types

```lisp
(type Line
    (let quantity: int 1)
    (let price: decimal 0)
    (property total: decimal
        (get (=> (round (* self.quantity self.price) 2))))

    (fn show ()
        (print self.quantity "x" self.price "=" self.total)))

(let line (Line :quantity 2 :price 49.90))
(line.show)
```

`let` with a type declares an instance attribute, and `property` declares a value computed by a `get` or `set` accessor. `type` declares a Python dataclass. `class` accepts the same members and declares a regular Python class. Models are declared with `model`, not `type` or `class`.

### Models

The ORM extension parses `model`, `extend` and `field`. To add a field and a method to a model already registered in Orun, put `extend` at the top level of an `.orb` file.

```lisp
(extend res-partner
    (field credit-limit: decimal 0)
    (fn has-credit (): bool
        (return (> self.credit-limit 0))))
```

Use a bare name like `res-partner` after `extend`. For a dotted model name, write `(extend #res.partner ...)` so Orbital can distinguish it from member access.

`field` declares an ORM-managed field. `property` declares a language-level property with a getter or setter. Importing this file adds `credit_limit` and `has_credit()` to the existing model. The compiler rejects attempts to override existing methods. See [Orbital models](models.md) for the Python helper equivalent and field options.

### Decorators, transactions and events

Decorators precede the declaration they apply to:

```lisp
(@transaction)
(@event)
(fn approve ()
    (set self.state "approved"))
```

The proposed [event registry](../events.md) resolves this method under `approve`. Python and Orbital share the same event instance. The planned `@before`, `@after` and `@around` handlers let other modules hook into the method.

### Queries

```lisp
(join (as #sale-order o)
    (join (as #res-partner p) on (= o.customer p.id))
    select o.number p.name o.total
    where (> o.total 0)
    order-by o.total desc
    limit 100)
```

A complete runnable program is `tests/test_orbital/examples/invoice.orb`.

## Using Orbital from Python

```python
import orun.orbital.importer
orun.orbital.importer.install()

import sales                                   # loads sales.orb from sys.path
sales.calculate_total(10, Decimal('25.50'))    # kebab-case → snake_case
```

Orbital names map to Python with hyphens turned into underscores (`calculate-total` → `calculate_total`). Syntax errors report the `.orb` file, line and column, and tracebacks show `.orb` source lines. See [python.md](python.md).

## Extensibility

Orbital grows through **extensions**, not parser changes. The reader is generic; every form beyond the reader — including `let`, `fn` and `type` — is registered in a `FormRegistry` by an extension. The core language is the `core` extension, and the ORM forms are the `orun.orbital.models` extension, installed by default.

An extension can:

- register new **forms** (`(menu ...)`, `(report ...)`) of a given **kind**: `expression` (anywhere), `declaration` (top level) or `member` (inside a body);
- define new **bodies** — the inside of a declaration — and choose which forms they accept, optionally extending existing bodies (the `model` body extends `type` and adds `field`);
- allow existing forms in its bodies (`extension.allow('menu', 'let')`);
- mark forms as **decoratable**, so `(@transaction)` and similar decorators can precede them;
- declare dependencies on other extensions with `requires`.

```python
# acme/orbital/menus.py
from orun.orbital.parser import Extension, FormKind

extension = Extension('acme.orbital.menus')
extension.body('menu')
extension.allow('menu', 'let')


@extension.form('menu', kind=FormKind.DECLARATION)
def menu(parser, form, ctx, decorators):
    name = parser.expect_identifier(form.items[1] if len(form.items) > 1 else None, form, 'menu name')
    return Menu(name, tuple(parser.parse_members(form.items[2:], 'menu')), span=form.span)


@extension.form('item', kind=FormKind.MEMBER, bodies=['menu'])
def item(parser, form, ctx, decorators):
    ...
```

```python
from orun.orbital.parser import default_registry, parse

registry = default_registry(['acme.orbital.menus'])
program = parse(source, 'sales.orb', registry=registry)
```

```lisp
(menu sales
    (let sequence 10)
    (item orders "Orders" :action #sale-order))
```

Extensions are safe to combine:

- A head or body can be registered only once; overriding a core form or another extension's form is an error that names the owner.
- Member forms are rejected outside their bodies, and bodies reject forms they do not accept.
- Installation pulls in `requires` first, is idempotent, and is all-or-nothing.
- Without its extension installed, a form is just an ordinary call.

Extensions add parsing. Compiling their nodes and their runtime behaviour belong to the subsystem that owns them; a node without a Python translation can set `compile_error` to give a clear message. Language interoperability holds across extensions too: Python and Orbital share the same event registry, execution context and transactions. See [extensions.md](extensions.md) for the full API.

## Status

| Area | State |
| --- | --- |
| Reader, core forms, form registry and extensions | Implemented |
| Exact decimal arithmetic and math builtins, `print` | Implemented |
| Compiling functions, types, statements and decorators to Python; `.orb` imports | Implemented |
| `extend` and its `field` members | Compiled and applied to registered Orun models |
| `model` | Compiled to `orun.db.models.Model` subclasses |
| `join` | Parsed only. Module compilation raises `OrbitalCompileError` |
| Operator contracts, block expressions, final loop semantics | Open design decisions (see [grammar.md](grammar.md) §18) |

## Documentation

| Page | Contents |
| --- | --- |
| [grammar.md](grammar.md) | Formal grammar (EBNF) and semantic rules |
| [classes.md](classes.md) | Declaring dataclasses with `type` and regular classes with `class` |
| [models.md](models.md) | Extending registered models and adding fields and methods |
| [async.md](async.md) | `async fn` and `await` |
| [context-managers.md](context-managers.md) | `with` and `async with` |
| [math.md](math.md) | Numbers, division and math builtins |
| [console.md](console.md) | `print` and console output |
| [python.md](python.md) | Importing `.orb` files and the Python mapping |
| [extensions.md](extensions.md) | Writing and installing extensions |
