# Record validation

Record validation is part of the model's `Rules` instrument, defined by
`RecordContract.Rules` in `orun/db/models/base.py`.

Validation checks whether a record satisfies business requirements. It raises
`ValidationError` when the record is invalid. Keep validation separate from
events and persistence hooks that perform business operations or side effects.

## API

```python
def validate(self, record: 'Model', *, update_fields=None, pre_save=False) -> None:
    ...
```

To validate a record explicitly:

```python
record.rules.validate(record)
```

The method returns `None` on success and raises
`orun.core.exceptions.ValidationError` on failure. The base implementation
does not modify the record, populate defaults, or save anything.

| Argument | Description |
| --- | --- |
| `record` | Model instance being validated. |
| `update_fields` | Optional collection of field names or attribute names to check. If omitted, all eligible concrete fields are checked. |
| `pre_save` | Internal save-path option. When true, exempts certain fields whose values are supplied by field save processing. Defaults to false. |

## Required fields

The base implementation iterates over `record._meta.concrete_fields`. It
checks fields with `required=True`, except those marked `db_readonly`.

A field is considered missing when its value belongs to its `empty_values`
collection or when it is a string containing only whitespace.

| Value | Required-field check |
| --- | --- |
| `None` | Fails for standard fields |
| `""` or a whitespace-only string | Fails |
| Empty list, tuple or dictionary | Fails when included in the field's `empty_values` |
| `0` or `False` | Passes the presence check |
| Non-empty string or other non-empty value | Passes the presence check |

The field's own empty-value definition is used, so specialized fields can
specify other empty values. Foreign keys are checked through their underlying
attribute (`field.attname`, such as `customer_id`) without resolving the
related object. Errors are reported using the declared field name
(`customer` in this example).

```python
from orun.db import models


class Order(models.Model):
    reference = models.CharField(64, required=True)
    quantity = models.IntegerField(null=False)
    active = models.BooleanField(default=False)
    notes = models.CharField(256)


order = Order(reference="SO-001", quantity=0, active=False)
order.rules.validate(order)  # Valid: zero and False are filled values.
```

The ORM also marks a non-primary-key field as required by default when
`null=False` and no explicit `required` argument is supplied.

## Errors

All missing required fields are collected into a single exception. The keys
of its `error_dict` are the declared model field names, and the exception's
`message_dict` provides the corresponding messages.

```python
from orun.core.exceptions import ValidationError

order = Order(reference="", quantity=None)

try:
    order.rules.validate(order)
except ValidationError as exc:
    errors = exc.message_dict
    # Handle or display the messages for reference and quantity.
```

For a missing value of `None` in a non-nullable field, the error code is
`null`. Otherwise, a missing required value produces the code `blank`.
Messages come from the field's configured `error_messages`.

## Automatic validation during persistence

The ORM invokes the rules during instance writes:

- `record.save()`: validates after the model's before-insert or before-update
  hook, before writing the concrete model's table. It uses `pre_save=True`.
  Raw fixture saves bypass this validation.
- `record.save(update_fields=...)`: validates only the selected fields.
- `record.update(**values)`: applies the new values, runs the legacy
  before-update hook, validates the supplied fields, and then performs the
  database update.

On the save path, fields with `auto_now`, `auto_now_add` on a new record,
or an applicable callable `on_insert_value` / `on_update_value` are skipped
because their values are supplied by field save processing. A direct
validation call uses `pre_save=False`, so it checks the current values
without these exemptions.

A partial write may leave unrelated missing fields unchecked. To validate
the whole record, call `record.rules.validate(record)` without
`update_fields`.

QuerySet and bulk write operations do not automatically invoke this method.
Database constraints remain responsible for protecting data integrity on
those paths.

## Extending validation

Models can implement additional rules by extending the inherited
`Rules` class. Preserve the keyword arguments and call the inherited
implementation to retain required-field validation.

```python
from orun.core.exceptions import ValidationError
from orun.db import models


class Order(models.Model):
    quantity = models.IntegerField(null=False)

    class Rules(models.Model.Rules):
        def validate(self, record, *, update_fields=None, pre_save=False):
            super().validate(
                record,
                update_fields=update_fields,
                pre_save=pre_save,
            )

            if update_fields is None or 'quantity' in update_fields:
                if record.quantity is not None and record.quantity < 0:
                    raise ValidationError({
                        'quantity': 'Quantity cannot be negative.',
                    })
```

For a rule involving multiple fields, determine whether any of those fields
are being updated and evaluate the resulting record state. A custom rule
that must run on every write may deliberately ignore `update_fields`.

## Current scope and limitations

- The base rule checks presence only; a populated field is not necessarily
  valid for its data type, choices, length, uniqueness or business constraints.
- It does not run `full_clean()` or replace the existing field validators.
- Non-concrete fields, including collection relationships, are outside the
  base required-field check.
- An exception blocks the validated write path but does not restore values
  already assigned to the in-memory record by `record.update()`.
- Additional business validations belong in custom rules. Validation should
  avoid effects such as generating records, sending messages or changing
  business state.

See [the model implementation](../../../orun/db/models/base.py) and
[regression tests](../../../tests/test_instruments/tests.py).
