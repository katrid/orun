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

The proposed `Model.Admin.folders` registry is a per-model dictionary of
type `dict[str, Folder]`. The [folder decorator](folders.md#the-folder-decorator-and-registry)
from `erp.admin.folders` registers each `Folder` instance under its stable
string key. Actions read these definitions from the same registry.

`Model.Admin.categories` identifies the relationships available
for shared classification. `Model.Admin.personal_folders` controls whether
the screen offers private organization. The category and personal folder settings remain proposals.

Only definitions and configuration belong on the instrument. Category values,
draft contents, personal folders and record memberships live in their
respective data stores. See [Folder metadata and behavior](folders.md).
