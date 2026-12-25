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


class Customer(AncestorModel):
    class Admin(AncestorModel.Admin):
        class Folders(AncestorModel.Admin.Folders):
            @classmethod
            def active(self):
                return FilterFolder(['=', 'active', True])

            @classmethod
            def starred(self):
                return ProviderFolder('starred')

            @classmethod
            def regions(self):
                return CategoryFolder('region')
```

### Choosing a return type

- Use `FilterFolder` when a condition on the action's records defines the
  folder. Here, `active()` selects customers whose `active` field is true.
- Use `ProviderFolder` when a registered provider determines which records
  to show. Here, `starred()` names the provider that resolves the current
  user's starred customers.
- Use `CategoryFolder` to group records by an existing relationship.
  Here, `regions()` identifies the `region` field. The action builds the
  tree from accessible regions and filters customers by the selected region.

### Provider classes

Implement each complex provider as a separate class. The folder method
only names the registered provider. For example, `starred()` returns
`ProviderFolder('starred')`. When the user opens Starred, the action
resolves `'starred'` to its provider. The provider class loads the current
user's starred customers within the action's scope and permissions.

The [draft provider](#drafts-and-pseudo-records) is another example.
Its class handles draft lookup and JSON decoding. The folder method
only returns `ProviderFolder('drafts')` when the provider is registered
under `'drafts'`.

### Inheritance and display

Views control placement and visibility.

Use the method name as the folder key within the model, independent of
the translated caption. Adding a folder to a child model must leave its
parent and siblings unchanged.

During model preparation, check for duplicate keys, invalid field references
and unresolved providers. Report the model and folder key for each error.
Use declaration order for display. Folders can have a localized caption,
an optional icon and an explicit server-side drop operation. Disable drops
by default.

### Example decisions for a customer list

| Folder | What the user sees | Behavior |
| --- | --- | --- |
| Active | Active customers | Default selection |
| Inactive | Inactive customers | Replaces the active selection |
| Starred | Customers starred by the current user | Uses the `starred` provider |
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

- Calling `starred()` returns `ProviderFolder` metadata without loading
  starred records or invoking the provider.
- A user opens Inactive from Customers and sees no suppliers.
- A saved draft with a missing required field reopens for editing. Promotion
  fails validation and leaves the draft intact.
- Dropping a product onto a second tag preserves the first tag.
- Two users open the same customer. A category change is visible to both
  users with access.
