# Model.Rules

Use a model's nested `Rules` class to group business logic that operates on
its records. The ORM creates a rules instance for the model class. Every
record of that model can access it through `record.rules`.

## Define and call a rule

The following example follows the pattern in the [instrument tests](../../tests/test_instruments/models.py).

```python
from orun.db import models


class NewModel(models.Model):
    class Rules(models.Model.Rules):
        def calc(self, record):
            return 10

    rules: Rules

    def calc(self):
        return self.rules.calc(self)


record = NewModel()
assert record.calc() == 10
assert record.rules.calc(record) == 10
```

The two methods named `calc` have different receivers. In `NewModel.calc`,
`self` is the record. In `Rules.calc`, `self` is the rules instance,
`self.model` is `NewModel`, and `record` is the object being processed.
Python binds only the rules instance when calling `record.rules.calc`,
so the caller passes the record explicitly.

The forwarding method is optional. It exposes `record.calc()` and lets the
model delegate to whichever rules implementation is active. A custom method
such as `calc` runs only when called.

## How the ORM binds rules

[RecordContract.Rules](../../orun/db/models/base.py) supplies the base class
available as `models.Model.Rules`. During model construction, `ModelBase`
collects inherited instruments and selects the nested `Rules` override when
present. The ORM instantiates the selected class with the model class.

| Expression | Meaning |
| --- | --- |
| `NewModel.Rules` | The rules class to subclass when extending this model |
| `NewModel.rules` | The instance installed by the rules constructor |
| `record.rules` | The same instance, accessed through a record |
| `record.rules.model` | The model class that owns the instance |

The annotation `rules: Rules` helps type checkers discover custom methods.
The constructor assigns the runtime value. Because records share the rules
instance, keep per-call data in local variables or on the record. Storing a
current record on `self` would make it visible to other calls.

## Extend an existing model

A helper can override a rule while preserving the previous implementation.
Continuing the example above, load the following helper after `NewModel`.

```python
class InstrumentedHelperModel(NewModel, helper=True):
    class Rules(NewModel.Rules):
        def calc(self, record):
            return super().calc(record) * 2


assert NewModel().calc() == 20
```

With `helper=True`, the ORM applies the helper to the original model.
The existing forwarding method now calls the override. Inheriting from
`NewModel.Rules` keeps the model's other rules available, and
`super().calc(record)` calls the previous implementation. The
[helper test](../../tests/test_instruments/tests.py) checks the result on
`NewModel` itself.

## Validation and persistence hooks

Call `record.rules.validate(record)` to check a record without saving it.
The base implementation returns `None` on success and raises
`ValidationError` for missing required values. When overriding `validate`,
forward `update_fields` and `pre_save` to `super().validate` to retain the
built-in checks. See [Record validation](../models/rules/validation.md)
for partial writes and field defaults.

The current [model implementation](../../orun/db/models/base.py) calls
different rules methods depending on the write path.

| Operation | Calls on `record.rules`, in order |
| --- | --- |
| Normal `record.save()` inserting a row | `validate(record, update_fields=update_fields, pre_save=True)`, then `after_insert(record, {})` |
| Normal `record.save()` updating a row | `validate(record, update_fields=update_fields, pre_save=True)`, then `after_update(record, {}, {})` |
| `record.update(**values)` | `before_update(record, {}, values)` before assigning the values, then `validate(record, update_fields=values)` before writing |

The empty dictionaries are placeholders. Avoid relying on them for change
history. The instance `update()` path calls the model's `after_update`
method directly and skips `rules.after_update`. The base rules class also
declares `before_insert`, `before_delete`, and `after_delete`. A method
declaration alone does not guarantee that a write path invokes it.
