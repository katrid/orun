# Extend an existing model

Import the model you want to extend and pass `helper=True` in the class declaration.
Without this flag, Orun creates a separate subclass. With it, Orun applies the
declarations directly to the original model and returns that same class.
Once the extension module loads, code using `OriginalModel` sees the additions too.

## Extension rules

- **Fields and class attributes** can be added or overridden.
- **Methods are always final.** You can add a method only if its name is unused.
  This includes checking inherited methods and methods added by other extensions.
  Calling `super()` does not make an override valid.

## Example

Assume `OriginalModel` already defines a `name` field and a `label_prefix`
class attribute. This helper updates both, adds a field, and introduces a method.

```python
from orun.db import models
from .models import OriginalModel


class NewModel(OriginalModel, helper=True):
    label_prefix = "Customer"
    external_code = models.CharField(max_length=32)

    class Meta:
        field_overrides = {"name": {"verbose_name": "Customer name"}}

    def customer_label(self):
        return f"{self.label_prefix}: {self.name}"
```

Use `Meta.field_overrides` to change individual settings on an existing field.
If `customer_label` already exists, choose a different name for the new method.
