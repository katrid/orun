# Orbital models

Use `model` at file scope to declare a new Orun model, and `extend` to add attributes, properties,
fields and methods to a registered one.

## Declare a model

This example declares two related models.

```lisp
(model sale-customer
    (field name: string :required true))

(model sale-order
    (let title "Sales orders")
    (field number: string :required true :label "Number")
    (field customer: #sale-customer)
    (field parent: #sale-order)
    (field total: (decimal 15 2) 0)
    (field state: string "draft")
    (property is-big: bool
        (get (=> (> self.total 1000))))
    (fn approve ()
        (set self.state "approved")))
```

Each declaration compiles to a regular `orun.db.models.Model` subclass. The Python equivalent of `sale-order` is

```python
from orun.db import models


class SaleOrder(models.Model):
    title = "Sales orders"
    number = models.CharField(512, required=True, label="Number")
    customer = models.ForeignKey(SaleCustomer)
    parent = models.ForeignKey("self")
    total = models.DecimalField(15, 2, default=0)
    state = models.CharField(512, default="draft")

    class Meta:
        name = "sale-order"

    @property
    def is_big(self):
        return self.total > 1000

    def approve(self):
        self.state = "approved"
```

Place the `.orb` file inside an installed app and import it with the app's other models.
With the [import hook](python.md) installed, Python code can import the class by name.

```python
from sales.models.order import SaleOrder  # sales/models/order.orb

order = SaleOrder(number="SO-1", total=1500)
order.approve()
```

### Names

| Item | Value for `(model sale-order ...)` |
| --- | --- |
| Registered name | `sale-order`, exactly as written |
| Python class | `SaleOrder` |
| Database table | `sale-order`, including the hyphen, plus the app's database schema if it has one |

The name must be a simple identifier. `(model #sale-order)` is a syntax error. Declaring a name
that is already registered raises `OrbitalCompileError` when the module runs. Use
[`extend`](#extend-a-model) to change an existing model.

### Members

A model accepts `field`, `property`, `let`, `const` and `fn`, described in
[ORM fields](#orm-fields) and [attributes and properties](#attributes-and-properties).

- An untyped `let` and a `const` create class attributes. A `let` with a type creates an instance attribute. `title` has no special meaning and does not set `verbose_name`.
- Member names must be unique after conversion to Python, so `is-big` and `is_big` conflict.
- Names starting with `_` and the name `Meta` are reserved. Other `Meta` options cannot be set from Orbital.
- A method may override one inherited from `Model`, such as `save`. This differs from `extend`.
  Call the inherited method with [`super`](classes.md#calling-the-ancestor), as in `(super.save)`.

### Relations

A field type such as `#sale-customer` creates a foreign key. The target must already be registered,
so declare it earlier in the file or import its module first. A model can refer to itself by its own name.
Two new models cannot refer to each other directly. Declare both, then add the second relation with `extend`.

As with Python models, Orun adds the primary key and, by default, the log fields `created_by`,
`created_on`, `updated_by` and `updated_on`. The `_by` fields refer to the user model, `auth.user` by default.

## Extend a model

This example adds a credit limit and a method to the partner model.

Import the `.orb` file after the application that owns the model has registered it.

```lisp
(extend res-partner
    (field credit-limit: (decimal 15 2) 0 :label "Credit limit")
    (fn has-credit (): bool
        (return (> self.credit-limit 0))))
```

The compiler emits a regular Python class definition with `helper=True`.
If `Partner` is the registered class, the equivalent Python is

```python
from orun.db import models


class PartnerCredit(Partner, helper=True):
    credit_limit = models.DecimalField(15, 2, default=0, label="Credit limit")

    def has_credit(self):
        return self.credit_limit > 0
```

Orun applies the helper to `Partner` and keeps the same class in the registry.
Existing Python callers can use `partner.has_credit()` directly. Orbital supplies
`self` for instance methods and removes the generated helper name from the module.

## Choose the target

| Declaration | Registry lookup |
| --- | --- |
| `(extend res-partner ...)` | Try `res-partner` first, then `res.partner`. |
| `(extend #res-partner ...)` | Same lookup. The prefix is optional for a simple name. |
| `(extend #res.partner ...)` | Select `res.partner` exactly. The prefix distinguishes the name from a member path. |

The target must already exist. To create a new model, see
[Declare a model](#declare-a-model).

## Attributes and properties

Use `let` without a type for a class attribute and `const` for a binding that Orbital code
cannot reassign. Use `let` with a type for a value that can vary by record, and `property`
for a value computed by a getter or handled by a setter.

```lisp
(extend res-partner
    (let currency-code "BRL")
    (const multiplier 2)
    (let credit-points: int 0)
    (let note: string null)
    (property credit-label: string
        (get (=> self.note))
        (set (=> (value: string) (set self.note value))))
    (property score: int
        (get (=> (* self.credit-points self.multiplier)))))
```

A `let` with a type is writable on each record and starts with the given value.
A property uses its `get` and `set` functions and must have at least one of them. A getter
alone makes the property read-only. Python callers can pass typed `let` members and
writable properties to the model constructor.

```python
partner = Partner(credit_points=3, credit_label="Approved")
assert Partner.currency_code == "BRL"
assert partner.note == "Approved"
assert partner.score == 6
assert Partner().credit_points == 0
```

Attributes and properties add no database columns. The values of typed
`let` members live on the instance. A custom setter can also write to an ORM field.

## Methods cannot override existing methods

Each member must have a new name. An attribute or property cannot hide an
existing method. The compiler checks the target class and its
ancestors, including methods added by earlier helpers. It checks Python names,
so `check-credit` conflicts with an existing `check_credit` method.
Changing the parameters or using `static fn` or `async fn` does not permit an override.

For example, Orun's `Model` defines `save`. This declaration fails during compilation.

```lisp
(extend #res.partner
    (fn save () (return true)))
```

For a model registered as `res.partner` that inherits `Model.save`, the diagnostic is

```text
credit.orb:2:5: cannot override method 'save' defined by 'Model' when extending 'res.partner'
```

No code in the file runs when compilation fails. Choose a new method name for
the additional behavior. Python helpers retain their existing override rules.

When a custom `compile_module(resolve_reference=...)` callback supplies the base
as a Python expression, Orun checks the resolved class before running the helper
body. This check also catches members added between compilation and execution.

## ORM fields

Use `field` for a value managed by the ORM.

| Field type | Orun field |
| --- | --- |
| `string` | `CharField` with `:max-length` defaulting to 512 |
| `int`, `bool` | `IntegerField`, `BooleanField` |
| `decimal`, `(decimal 15 2)` | `DecimalField` with default or explicit precision and scale |
| `#res-partner` | `ForeignKey` to the registered model |

An optional default follows the type. Supported metadata includes `:label`,
`:help-text`, `:required`, `:null`, `:readonly`, `:unique` and `:db-index`.
A foreign key named `customer` also reserves `customer_id`.

Importing a declaration or an extension changes models in memory only. Use the application's
schema upgrade process to create tables and add columns.
