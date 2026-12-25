# Orbital — Extensions

**Framework:** Orbe
**Status:** Implemented in `orun/orbital/parser.py`.

An extension adds new forms to Orbital without changing the parser. The [grammar](grammar.md) describes this as the language extension registry: the reader stays generic, and each module registers the semantic handlers for its own forms.

The core language is itself an extension (`core`). The Orbe ORM forms (`model`, `extend`, `field`, `join`) are the `orun.orbital.models` extension, in `orun/orbital/models.py`: a complete example of an extension.

## Concepts

| Term | Meaning |
| --- | --- |
| **Form** | A list whose head names it, such as `(menu ...)`. An extension registers a handler for the head. |
| **Kind** | Where a form may appear: `expression` (anywhere an expression is), `declaration` (top level of a program), or `member` (only inside a body). |
| **Body** | The members of a declaration, such as the inside of `(type ...)` or `(model ...)`. Each body lists the forms it accepts. |
| **Registry** | A `FormRegistry` holding the installed forms and bodies. The parser dispatches every form through it. |

Built-in bodies:

| Body | Defined by | Members |
| --- | --- | --- |
| `type` | `core` | `let`, `const`, `property`, `fn` (with `static`/`async`) |
| `class` | `core` | everything in `type` |
| `model` | `orun.orbital.models` | everything in `type`, plus `field` |

A body can extend other bodies: it accepts their members too, including members added to them later by other extensions.

## Writing an extension

An extension is a module with a module-level `extension`:

```python
# acme/orbital/menus.py
from dataclasses import dataclass

from orun.orbital.parser import Extension, FormKind, Node, OrbitalSyntaxError

extension = Extension('acme.orbital.menus')


@dataclass(slots=True)
class Menu(Node):
    name: str
    members: tuple


@dataclass(slots=True)
class Item(Node):
    name: str
    label: Node
    kwargs: tuple


extension.body('menu')            # a new body
extension.allow('menu', 'let')    # accept an existing core form in it


@extension.form('menu', kind=FormKind.DECLARATION)
def menu(parser, form, ctx, decorators):
    name = parser.expect_identifier(form.items[1] if len(form.items) > 1 else None, form, 'menu name')
    return Menu(name, tuple(parser.parse_members(form.items[2:], 'menu')), span=form.span)


@extension.form('item', kind=FormKind.MEMBER, decoratable=True, bodies=['menu'])
def item(parser, form, ctx, decorators):
    name = parser.expect_identifier(form.items[1] if len(form.items) > 1 else None, form, 'item name')
    if len(form.items) < 3:
        raise OrbitalSyntaxError(f"item '{name}' requires a label", form.span)
    label = parser.parse_expression(form.items[2], ctx)
    return Item(name, label, parser.parse_named_arguments(form.items[3:], ctx, form), span=form.span)
```

This accepts:

```lisp
(menu sales
    (let sequence 10)
    (item orders "Orders" :action #sale-order))
```

### The Extension API

| Method | Description |
| --- | --- |
| `Extension(name, requires=[...])` | Create an extension. Name importable extensions after their module path. `requires` lists extensions that must be installed first. |
| `extension.body(name, extends=[...])` | Define a body. Members of each body in `extends` are accepted too. |
| `extension.allow(body, *heads)` | Accept forms that are already registered (core forms, or forms from a required extension) in a body. |
| `@extension.form(head, kind=..., decoratable=False, bodies=[...])` | Register the decorated function as the handler for `(head ...)`. A `member` form must list the bodies that accept it. Set `decoratable=True` if decorators such as `(@transaction)` may precede it. |

Steps apply in the order they are written: define a body before the forms that are members of it.

### Handlers

A handler receives `(parser, form, ctx, decorators)` and returns an AST node, usually a dataclass subclassing `Node` with a `span`:

| Argument | Description |
| --- | --- |
| `parser` | The `Parser`. Use its helpers to parse the parts of the form. |
| `form` | The raw `SList`: `form.items[0]` is the head, the rest are the arguments as reader nodes. |
| `ctx` | The `Context`: whether `return` and `await` are allowed. |
| `decorators` | The `Decorator` nodes written before the form (empty unless `decoratable`). |

Parser helpers for handlers:

| Helper | Parses |
| --- | --- |
| `parser.parse_expression(node, ctx)` | Any expression. |
| `parser.parse_members(nodes, body)` | The members of a body, with decorators attached. |
| `parser.parse_named_arguments(nodes, ctx, form)` | `:name value` pairs, rejecting duplicates. |
| `parser.parse_arguments(nodes, ctx, form)` | Positional arguments, then named arguments. |
| `parser.parse_type(node, form)` | A type expression. |
| `parser.parse_typed_header(form, what)` | The `name: type` after the head, as in `(field name: type ...)`. |
| `parser.parse_parameters(node, ctx)` | A typed parameter list. |
| `parser.expect_identifier(node, form, what)` | A simple name; reports `what` in the error. |

Functions from `orun.orbital.parser` for inspecting reader nodes:

| Function | Description |
| --- | --- |
| `is_symbol(node, text=None)` | Whether `node` is a symbol, optionally with the given text. |
| `is_kind(node, TokenKind.X)` | Whether `node` is an atom of a token kind, such as `TokenKind.REFERENCE`. |
| `head_text(node)` | The head of a list form when it is a simple name or operator, else `None`. |
| `split_named(items)` | Splits arguments into the positional items and the `:name value` items after them. |

Raise `OrbitalSyntaxError(message, node.span)` for malformed forms so the error points at the source.

### Compiling

If a node type has no Python expression form, set a `compile_error` class attribute on it. `compile_expression` then reports that message instead of a generic one:

```python
@dataclass(slots=True)
class Menu(Node):
    name: str
    members: tuple
    compile_error = 'declarations cannot be compiled as expressions'
```

## Installing extensions

```python
from orun.orbital.parser import default_registry, parse

registry = default_registry(['acme.orbital.menus'])
program = parse(source, 'sales.orb', registry=registry)
```

- `default_registry(extensions)` installs the core language, the default extensions (`orun.orbital.models`) and the given extensions, each as an object or a module path.
- `core_registry()` installs only the core language.
- `registry.install(extension)` installs one more extension into an existing registry.

Installing:

- installs the extension's `requires` first, importing them by module path when needed;
- does nothing if the same extension is already installed;
- is all-or-nothing: if any step fails, the registry is left unchanged.

Without its extension, a form is just an ordinary call: `(menu sales)` parses as a call to `menu`.

## Rules

An extension cannot change the fundamental syntax or silently override other forms:

- A head can be registered only once. Registering a core form, or another extension's form, raises an error that names the owner: `core form 'let' is already registered by the core language and cannot be overridden`.
- A body can be defined only once.
- Two different extensions cannot share a name.
- A `member` form is rejected outside its bodies: `'item' is only valid inside a menu body`.
- A body rejects forms it does not accept: `'field' is not a valid member of a menu body`.

Extensions add parsing only. Compiling the new nodes, and runtime behaviour, belong to the subsystem that owns them.
