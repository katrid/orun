# Folder metadata and behavior

**Status — Python API proposal for review.** The [Model.Admin instrument](models.md)
stores all folder definitions in `Model.Admin.Folders`. Actions for the same
model can reuse filters, providers and relationship-based categories.

## System folders

Declare system folders in a nested `Folders` class inside the model's
`Admin` class. Inherit from `AncestorModel.Admin.Folders` to keep the
ancestor's folders available.

Every method in `Model.Admin.Folders` must be a `@classmethod` that returns
exactly one `Folder` metadata object. Each method describes one folder.
Keep helper methods outside this class. Folder methods must never query
records, compute counts, execute provider logic or modify data.

`FilterFolder`, `ProviderFolder` and `CategoryFolder` are subclasses of
`Folder`. Each describes how the action should resolve the folder.

In this example, `Customer` inherits a `region` foreign key.

```python
from erp.admin.folders import CategoryFolder, FilterFolder, ProviderFolder
from orun.utils.translation import gettext


class StarredProvider:
    def get_queryset(self):
        ...


class Customer(AncestorModel):
    class Admin(AncestorModel.Admin):
        class Folders(AncestorModel.Admin.Folders):
            @classmethod
            def active(cls):
                return FilterFolder(['=', 'active', True], name=gettext('Active'))

            @classmethod
            def starred(cls):
                return ProviderFolder(StarredProvider, name=gettext('Starred'))

            @classmethod
            def regions(cls):
                return CategoryFolder('region', name=gettext('Regions'))
```

### Display names

Set the display name with the optional `name=` keyword on any `Folder`
subclass. Use `gettext()` for translatable labels. The method name remains
the stable folder key across languages. For example, translating the label
**Starred** leaves the key `starred` unchanged.

If you omit `name`, the framework derives a readable label from the method
name. For example, `pending_orders` becomes **Pending orders**.

### Choosing a return type

- Use `FilterFolder` when a condition on the action's records defines the
  folder. Here, `active()` selects customers whose `active` field is true.
- Use `ProviderFolder` when a provider class determines which records
  to show. Pass the class itself, as in `ProviderFolder(StarredProvider)`.
- Use `CategoryFolder` to group records by an existing relationship.
  Here, `regions()` identifies the `region` field. The action builds the
  tree from accessible regions and filters customers by the selected region.

### Provider classes

Implement each complex provider as a separate class with an instance
method named `get_queryset(self)`. The folder method only returns metadata
that references the class. It must leave instantiation and query execution
to the framework.

In the example, `starred` is the folder key. When the user opens Starred,
the framework calls `get_queryset()` on a `StarredProvider` instance to
obtain the current user's starred customers within the action's scope
and permissions.

For [drafts](#drafts-and-pseudo-records), a folder method could return
`ProviderFolder(DraftProvider)`. The `DraftProvider` class handles draft
lookup and JSON decoding.

### Inheritance and display

Views control placement and visibility.

Adding a folder to a child model must leave its
parent and siblings unchanged.

During model preparation, check for duplicate keys, invalid field references
and invalid provider classes. Report the model and folder key for each error.
Use declaration order for display. Folders can have a localized caption,
an optional icon and an explicit server-side drop operation. Disable drops
by default.

### Example decisions for a customer list

| Folder | What the user sees | Behavior |
| --- | --- | --- |
| Active | Active customers | Default selection |
| Inactive | Inactive customers | Replaces the active selection |
| Starred | Customers starred by the current user | Uses `StarredProvider` |
| Drafts | Accessible customer drafts | Opens a draft editor |
| Deleted | Recoverable customer records | Offer only when a recovery provider exists |

The action keeps the customer restriction throughout navigation. Active is
a replaceable default. Opening Inactive selects inactive customers without
also requiring them to be active. If an action permanently excludes inactive
records, omit Inactive for that action. Always enforce access rules on the
server, including for counts and alternative providers.

### Drafts and pseudo-records

The existing [draft model](../../../../orun/contrib/admin/models/draft.py)
stores content as text and identifies the target model through its content
type. The proposed provider selects drafts by target model, visibility and
action context. Actions sharing a model may need additional context to
distinguish customer drafts from supplier drafts.

The provider decodes JSON into a temporary record compatible with the
model's display fields. Preserve the draft identity separately from any
business record ID. Missing required fields are allowed while editing.
If the payload is invalid, identify the affected draft and preserve its
original text so the remaining drafts can still be opened.

Saving updates the draft content. Discarding affects only the draft.
Promotion requires an explicit operation with normal model permissions
and validation. Mark the draft as converted only after successful persistence.
A failed promotion must leave it editable.

## Categories

Pass the **field name** on the current model to `CategoryFolder`. For
example, `regions` is the folder key and `region` is the field name.
During model preparation, verify that the field is a `ForeignKey` or
`ManyToManyField`. The ORM supplies the related model. Each declaration
produces its own tree, using related records' display names and hierarchy.
Show a flat list when the related model has no hierarchy.

| Existing field | Selecting a related record | Dropping a record when enabled |
| --- | --- | --- |
| `ForeignKey` | Show records whose field points to the selection | Replace the foreign key with the selected value |
| `ManyToManyField` | Show records linked to the selection | Add the link and preserve other memberships |

For example, a product can expose both `CategoryFolder('category')` and
`CategoryFolder('tags')`. Dropping a product onto a category changes its
`category` foreign key. Dropping it onto a tag adds a link through the
existing many-to-many table. Neither operation needs a separate admin
category model.

Selection respects the action's restrictions and access rules. Enable
drops only for writable relationships. Apply normal write permissions,
validation and business rules on the server because these changes affect
shared business data.

## Review scenarios

- Changing languages updates the Starred label and preserves the `starred` key.
- Calling `starred()` neither instantiates the provider nor calls `get_queryset()`.
- A user opens Inactive from Customers and sees no suppliers.
- A saved draft with a missing required field reopens for editing. Promotion
  fails validation and leaves the draft intact.
- Dropping a product onto a second tag preserves the first tag.
- Two users open the same customer. A category change is visible to both
  users with access.
