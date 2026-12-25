# Constraints

Model constraints live in `Meta.constraints`. When Orun generates a model's table
metadata (stored in the database as JSON), every constraint in that list is
added to it. Each entry is an instance of a `Constraint` subclass from
`orun.db.models`:

| Class | Type | Identity (used to detect duplicates) |
|-------|------|--------------------------------------|
| `UniqueConstraint(fields, *, name=None, deferred=False)` | `UNIQUE` | the field list |
| `CheckConstraint(name, check, *, deferred=False)` | `CHECK` | the check expression |
| `ForeignKeyConstraint(field, *, name=None, deferrable='NOT VALID', auto_created=False)` | `FOREIGN KEY` | the field name |

You declare `UNIQUE` and `CHECK` constraints yourself. `FOREIGN KEY` constraints
are registered automatically by the fields that need them.

```python
from orun.db import models


class Product(models.Model):
    name = models.CharField(max_length=100)
    vendor = models.ForeignKey('test_metadata.vendor', on_delete=models.CASCADE)

    class Meta:
        name = 'test_metadata.product'
        constraints = [
            models.UniqueConstraint(['name'], name='uq_test_metadata_product_name'),
        ]
```

`Product._meta.constraints` contains:

1. `UniqueConstraint(['name'])`: declared in `Meta`;
2. `ForeignKeyConstraint('vendor', auto_created=True)`: registered by the field.

Declared constraints come first and automatic ones are appended after them.

## Foreign key constraints

A field registers a `ForeignKeyConstraint` in two cases:

- it is a **relation**: a `ForeignKey` or `OneToOneField`;
- it is a **plain field declared with `references`**, which points to a column of
  another table without being a relation.

### Relations

Every `ForeignKey` and `OneToOneField` gets a constraint on its column, pointing
to the target field of the related model (its primary key unless `to_field` says
otherwise).

The parent link of multi-table inheritance (`<parent>_ptr`) is a `OneToOneField`,
so it gets one too.

Pass `db_constraint=False` to keep the relation without a database constraint:

```python
created_by = models.ForeignKey('auth.user', db_constraint=False)
```

### Plain fields with `references`

Any field can reference a column of another table by passing `references` when it
is created. The field keeps its own type and value: there is no related object
and no reverse accessor, only the database constraint.

| Form | Example | Referenced column |
|------|---------|-------------------|
| A model attribute | `references=Vendor.name` | that field |
| A `(model name, field name)` tuple | `references=('test_metadata.product', 'name')` | that field |
| A model name | `references='test_metadata.product'` | the model's primary key |

```python
class ModelWithReferences(models.Model):
    name = models.CharField()
    ref_name1 = models.CharField(references=Vendor.name)
    ref_name2 = models.CharField(references=('test_metadata.product', 'name'))
    ref_id1 = models.BigIntegerField(references='test_metadata.product')
```

The referenced column should be unique (a primary key or a unique field), since
most databases require it for a foreign key. An invalid reference raises
`ValueError` when metadata is generated.

### When a constraint is registered

In both cases, the constraint is registered only when all of these are true:

- the model is not abstract (abstract models have no table);
- the field is local to the model. A field inherited from a **concrete** parent
  lives in the parent's table, so the parent owns the constraint. A field
  inherited from an **abstract** parent is copied into the child, so the child
  registers it;
- the field asks for a constraint: `db_constraint=True` (the default) for a
  relation, `references` set for a plain field;
- the field is concrete, has a column and is not many-to-many.

The constraint is checked again when metadata is generated. If the field was
changed after registration (for example through `field_overrides`) so that it no
longer meets these conditions, the constraint stays in the list but produces no
metadata.

### Generated metadata

The target model and column are looked up only when metadata is generated, so a
string such as `'res.partner'` works even if that model is loaded later.

| | Relation | Plain field with `references` |
|--|----------|-------------------------------|
| Name | `fk_<model qualname>__<column>`, dots replaced by underscores | `fk_ref__<column>` |
| `on_delete` / `on_update` | `"CASCADE"` only when the field uses `DB_CASCADE`, otherwise `null` | always `"CASCADE"` |
| `references` | `[[schema, table], [column]]` of the target field | `[[schema, table], [column]]` of the referenced column |
| `deferrable` | `"NOT VALID"` | `"NOT VALID"` |

`models.CASCADE` is handled by Orun in Python, so it gives `null`. Only
`DB_CASCADE` makes the database cascade.

`Product.vendor` (relation):

```json
{
  "name": "fk_test_metadata_product__vendor_id",
  "type": "FOREIGN KEY",
  "deferrable": "NOT VALID",
  "expressions": ["vendor_id"],
  "references": [[null, "test_metadata_vendor"], ["id"]],
  "on_delete": null,
  "on_update": null,
  "auto_created": true
}
```

`ModelWithReferences.ref_name1` (plain field):

```json
{
  "name": "fk_ref__ref_name1",
  "type": "FOREIGN KEY",
  "deferrable": "NOT VALID",
  "expressions": ["ref_name1"],
  "references": [[null, "test_metadata_vendor"], ["name"]],
  "on_delete": "CASCADE",
  "on_update": "CASCADE",
  "auto_created": true
}
```

### Overriding the automatic constraint

To give a foreign key constraint your own name, declare it in `Meta.constraints`
by field name. This works for both relations and plain fields. The automatic one
is then skipped, because both have the same identity:

```python
class Order(models.Model):
    customer = models.ForeignKey('res.partner')

    class Meta:
        constraints = [
            models.ForeignKeyConstraint('customer', name='fk_order_customer'),
        ]
```

A declared constraint has `auto_created` set to `false` in the metadata.

## Friendly error messages

When the database rejects a statement because of a constraint, Orun looks up the
constraint name in the model data dictionary and replaces the raw database
message with a friendly one. This applies to the inserts, updates and deletes
that the ORM runs. SQL you run yourself on a cursor keeps the database message.

The lookup goes through the model that owns the constraint (the table the
database reports) in this order:

1. `Meta.db_messages`: a dictionary of constraint name → message that you write;
2. the constraint's own message. Foreign key constraints build one from the
   referenced model's `verbose_name`; `UNIQUE` and `CHECK` constraints have none.

If neither gives a message, the database message is kept.

```python
class Product(models.Model):
    name = models.CharField(max_length=100)

    class Meta:
        db_messages = {
            'db_messages_unique_product_name': 'Product name must be unique',
        }
        constraints = [
            models.UniqueConstraint(['name'], name='db_messages_unique_product_name'),
        ]
```

### Foreign key messages

A foreign key can be violated from either side, and each side has its own message:

| Situation | Message |
|-----------|---------|
| A row points to a record that doesn't exist (insert or update) | `The **vendor** selected in "Vendor" does not exist.` |
| A record is deleted or changed while rows still point to it | `This **vendor** cannot be deleted or changed because it is referenced by **items**.` |

The messages use the referenced model's `verbose_name`, the field's label and the
referencing model's `verbose_name_plural`. Error messages are Markdown: both model
names are wrapped in `**` (bold). Messages you write in `db_messages` are Markdown
too.

The messages are translated with `gettext`
(`FK_INVALID_MESSAGE` and `FK_REFERENCED_MESSAGE` in
`orun.db.models.constraints`).

The second message only appears when the database refuses the delete. That
happens with `on_delete=DB_PROTECT`, which leaves the check to the database. With
`CASCADE`, `PROTECT` or `SET_NULL`, Orun handles the related rows in Python before
deleting. A field with `references` is always `ON DELETE CASCADE` and
`ON UPDATE CASCADE`, so only the first message applies to it.

To replace a foreign key message, add the constraint name to `db_messages`:

```python
class Item(models.Model):
    vendor = models.ForeignKey(Vendor, on_delete=DB_PROTECT, null=True)

    class Meta:
        db_messages = {
            'fk_db_messages_item__vendor_id': 'Choose an existing vendor',
        }
```

### The exception

The error is raised as `orun.db.utils.ForeignKeyViolation`, a subclass of
`IntegrityError`. Besides the friendly message (`str(exc)`), it carries:

| Attribute | Content |
|-----------|---------|
| `constraint_name` | name of the violated constraint |
| `schema_name`, `table_name` | the table that owns the constraint |
| `db_message` | the original database message, set only when it was replaced |

When the message is replaced, the driver's exception (for example
`psycopg2.errors.ForeignKeyViolation`) is no longer chained to the error, so logs
and tracebacks show only the friendly message. Use `db_message` to see the
original one.

### Errors sent to the client

RPC calls send these errors to the client as an `ErrorInfo`, which also carries
the model, field and constraint names. See [Errors](errors.md).

### Long constraint names

PostgreSQL silently truncates identifiers to 63 bytes, so a long generated name
such as `fk_<schema>_<table>__<column>` is reported cut short in the error. Orun
compares names truncated to the backend's `max_name_length()`, so both the
constraint and its `db_messages` key can be written with the full name.

### Limitations

- Only the PostgreSQL backend reports the constraint name, so friendly messages
  are PostgreSQL only. SQLite and DuckDB keep the database message.
- PostgreSQL reports the referencing table for both kinds of foreign key error,
  so Orun tells them apart from the statement that failed, without reading the
  error text. If the statement wrote the foreign key column (an `INSERT`, or an
  `UPDATE` that sets it), the referenced record is missing. Otherwise (a
  `DELETE`, or an `UPDATE` of the referenced key), the record is still in use.

## Duplicates are not allowed

Every constraint, declared or automatic, goes through `Options.add_constraint()`:

- If a constraint with the same identity is already registered, the new one is
  ignored and the existing one is returned. A constraint declared twice in
  `Meta.constraints` is kept once.
- If a **different** constraint reuses the name of an existing one,
  `ImproperlyConfigured` is raised.

```python
opts = Product._meta
existing = opts.add_constraint(models.ForeignKeyConstraint('vendor', auto_created=True))
assert existing.auto_created  # the one registered by the field; nothing was added
```

Each concrete model has its own constraints list, so constraints registered on one
model never appear on another model that shares the same `Meta` class.

## Writing a new constraint type

Subclass `Constraint` and implement:

- `get_metadata()`: return an `orun.db.metadata.Constraint`, or `None` to emit
  nothing;
- `identity()`: return a hashable key that is equal for equivalent constraints.
  The default is `(type, name)`;
- `clone()`: return a copy. It is called when name placeholders (`{schema}`,
  `{model}`) are filled in for each model.
