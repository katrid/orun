# Model.Admin

In the proposed Python API for `erp.admin`, each model keeps its administrative
metadata on the **Model.Admin instrument**. Every action that opens the model
can reuse these definitions. A model can participate in several actions without
duplicating its sidebar configuration.

## Existing behavior

The [current admin helper](../../../../orun/contrib/admin/models/base.py)
defines a nested `Admin` class. The [draft model](../../../../orun/contrib/admin/models/draft.py)
specializes it by inheriting from `AdminModel.Admin`.

| Existing member | Purpose |
| --- | --- |
| `readonly` | Indicates whether admin operations should treat the model as read-only. |
| `prepare_field_choices_params` | Adjusts the filters used to look up related records. |
| `get_field_help_text` | Reads field help and falls back to model documentation. |
| `get_record_info` | Retrieves creation and update details for a record. |

The ORM has a separate [instrument mechanism](../../../../orun/db/models/base.py).
It tracks registered instrument classes in `__model_instruments__` and
initializes them with the model. The [instrument tests](../../../../tests/test_instruments/models.py)
illustrate registration, subclassing and helper extensions. The existing
admin helper defines a nested class without an explicit registration hook.
The instrument integration below is proposed for `erp.admin`.

## Proposed instrument contract

- **Ownership.** The admin module supplies the base instrument. A model
  specializes its inherited Admin definition to declare administrative
  metadata. The ORM only needs its generic instrument lifecycle.
- **Inheritance.** Start with the inherited definitions. A subclass or
  [model helper](../../../../docs/models/extending.md) can add metadata.
  Build a fresh collection for each model so a change cannot leak into a
  parent or sibling. Reinitializing a model must produce the same definitions.
- **Resolution.** Validate declarations against the completed model. Resolve
  action and user context when opening the screen. Never cache a user's
  results on the shared instrument.
- **Boundaries.** Keep business fields and validation on the model and its
  rules. Views control layout. The server checks permissions independently
  of which controls the interface displays.

## Folder metadata

Define `Folders` inside `Admin` by subclassing `AncestorModel.Admin.Folders`.
Every method in `Model.Admin.Folders` must be a `@classmethod` that returns
exactly one `Folder` metadata object. These methods only describe folders.
They must never load records or execute provider logic.

- `FilterFolder` specifies a filter condition.
- `ProviderFolder` takes a provider class directly, as in
  `ProviderFolder(StarredProvider)`.
- `CategoryFolder` identifies an existing `ForeignKey` or `ManyToManyField`
  used for shared classification.

Set the [display name](folders.md#display-names) on the returned object,
for example `ProviderFolder(StarredProvider, name=gettext('Starred'))`.
If omitted, the label defaults to a readable version of the method name.
The method name always serves as the folder key.

Implement complex providers as [separate classes](folders.md#provider-classes)
with a `get_queryset(self)` method.
See the [example](folders.md#system-folders) and
[category selection and assignment rules](folders.md#categories).

Only definitions and configuration belong on the instrument. Related records,
memberships and draft contents remain in their respective data stores.
