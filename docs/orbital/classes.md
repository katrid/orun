# Orbital — Types and classes

**Framework:** Orbe
**Status:** Implemented in `orun/orbital/parser.py` and `orun/orbital/compiler.py`.

Orbital has two forms for declaring a class outside the ORM:

- `type` declares a Python dataclass. Use it for values, such as an amount of money or an invoice line.
- `class` declares a regular Python class. Use it for objects with their own identity, such as a cart or a service.

Both accept the same members. To declare an ORM model, use [`model`](models.md).

```ebnf
type-definition  = "(", "type", identifier, [ [ "extends" ], path ],
                   { type-member }, ")" ;
class-definition = "(", "class", identifier, [ [ "extends" ], path ],
                   { type-member }, ")" ;
type-member      = binding | constant | decorated-property | decorated-function ;
```

## Declaring a type

```lisp
; sales.orb
(type Money
    (let amount: decimal 0)
    (let currency: string "BRL"))
```

The Python equivalent is:

```python
@dataclass
class Money:
    amount: None = 0
    currency: None = 'BRL'
```

Each `let` with a type is a dataclass field. Orbital does not emit its types, so the annotations are always `None`.

```python
>>> from sales import Money
>>> Money(amount=10)
Money(amount=10, currency='BRL')
>>> Money(10) == Money(10)
True
```

## Declaring a class

```lisp
; sales.orb
(class Cart
    (let total: decimal 0)
    (fn add (amount: decimal)
        (set self.total (+ self.total amount))))
```

The Python equivalent is:

```python
class Cart(OrbitalObject):
    __orbital_properties__ = ('total',)
    total = 0

    def add(self, amount):
        self.total = self.total + amount
```

`OrbitalObject`, from `orun.orbital.runtime`, supplies the constructor and `repr`.

```python
>>> from sales import Cart
>>> cart = Cart()
>>> cart.add(10)
>>> cart
Cart(total=10)
>>> Cart() == Cart()
False
```

## Inheritance

A type can extend another type, and a class can extend another class. The ancestor follows the name:

```lisp
(type Price extends Money
    (let discount: decimal 0))

(class SpecialCart extends Cart
    (let discount: decimal 0)
    (fn payable (): decimal
        (return (- self.total self.discount))))
```

The word `extends` is optional: `(class SpecialCart Cart ...)` means the same. These compile to `@dataclass class Price(Money):` and `class SpecialCart(Cart):`.

```python
>>> Price(100, discount=15)
Price(amount=100, currency='BRL', discount=15)
>>> SpecialCart(total=100, discount=15).payable()
85
```

- The constructor accepts inherited attributes as well as new ones. In a `type`, the inherited ones come first in the positional order.
- A member with the same name as an inherited one replaces it. Use [`super`](#calling-the-ancestor) to call the replaced one.
- In a `type`, replace an inherited `let` that has a type only with another one that has a type. The dataclass constructor still assigns the inherited field, so it would override a `const` or an untyped `let` and fail on a read-only property.
- The ancestor must be defined first. It can also be a Python class available to the module, or a dotted path such as `sales.Cart`.
- Only one ancestor is allowed.

Avoid mixing the two forms, because their constructors differ:

- A `class` that extends a `type` keeps the constructor of the `type`, which does not accept the new attributes. The same applies to a `class` that extends a Python class.
- A `type` that extends a `class` gets a dataclass constructor, which does not accept the inherited attributes.

## Calling the ancestor

`super` works as in Python. `(super.add amount)` compiles to the equivalent of `super().add(amount)`:

```lisp
(class LoggedCart extends Cart
    (fn add (amount: decimal)
        (print "adding" amount)
        (super.add amount)))
```

| Orbital | Python |
| --- | --- |
| `(super.add amount)` | `super().add(amount)` |
| `super.label` | `super().label` |
| `(await (super.load))` | `await super().load()` |
| `(let parent (super))` | `parent = super()` |

- `super` is valid in non-static methods and property accessors, including lambdas inside them. Anywhere else it is a compile error.
- Use `super.name` for methods and properties. For a `let` it gives the default value, not the value of the instance. Use `self.name` instead.
- `(set super.name ...)` is a compile error. Use `(set self.name ...)`.
- `super` is a reserved name, so it cannot name a variable, parameter, function or member.
- It also works in the methods of a [`model`](models.md), but not in `extend`, whose methods are added to the model itself.

## Differences

| | `type` | `class` |
| --- | --- | --- |
| Python result | `@dataclass class Name:` | `class Name(OrbitalObject):` |
| Constructor arguments | Positional or keyword | Keyword only |
| Property with `set` in the constructor | Rejected | Accepted |
| Equality | By field values, between instances of the same type | By identity |
| Hashable | No | Yes |
| List or `type` instance as the value of a typed `let` | `ValueError` on import | One object shared by all instances |

An unknown constructor argument raises `TypeError` in both.

## Members

| Member | Meaning |
| --- | --- |
| `(let name: T value)` | Instance attribute with a default value, accepted by the constructor |
| `(let name value)` | Class attribute, shared by all instances |
| `(property name: T (get ...) (set ...))` | Property with a getter, a setter or both. Without `set`, it is read-only |
| `(const name value)` | Class attribute that Orbital code cannot reassign; see [Constants](grammar.md#constants) |
| `(fn name (...) ...)` | Method with an implicit `self` |
| `(static fn name (...) ...)` | Static method, without `self` |
| `(async fn name (...) ...)` | Async method; see [Async functions](async.md) |

As in a Python dataclass, the type is what distinguishes an instance attribute from a class attribute. A `let` always needs a value, so use `null` when there is no default: `(let note: string null)`.

`property` is only for values computed by accessors. A property without `get` or `set` is a syntax error.

The constructor accepts the `let` members that have a type. It does not accept an untyped `let`, a `const` or a property, except for the properties of a `class` noted above.

```lisp
(type Line
    (const tax-rate 0.10)
    (let quantity: int 1)
    (let price: decimal 0)
    (property total: decimal
        (get (=> (* self.quantity self.price))))
    (fn tax (): decimal
        (return (* self.total self.tax-rate)))
    (static fn free (): Line
        (return (Line :price 0))))

(let line (Line :quantity 2 :price 49.90))
(print line.total (line.tax))    ; 99.80 9.9800
```

## Default values

The value of a `let` is evaluated once, when the module is imported, not for each instance.

A `type` rejects unhashable default values, because every instance would share the same object:

```lisp
(type Product
    (let price: Money (Money)))    ; ValueError: mutable default ... for field price is not allowed
```

Use `null` and pass the value when creating the instance:

```lisp
(type Product
    (let price: Money null))

(let product (Product :price (Money 10)))
```

## Decorators

Decorators precede the declaration. On a `type`, they receive the finished dataclass.

```lisp
(@register)
(type Money
    (let amount: decimal 0))
```

Here `register` stands for any decorator available to the module.

## Restrictions

- `type` and `class` are valid only at the top level of a file, not inside functions or other declarations.
- `field` is valid only in `model` and `extend`.
