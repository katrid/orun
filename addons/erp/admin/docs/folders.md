# Folder metadata and behavior

**Status — Python API proposal for review.** The [Model.Admin instrument](models.md)
stores the model's folder metadata. The sidebar combines three groups that
share a visual hierarchy but have different owners and write behavior.

| Group | Source | Effect of dropping a record |
| --- | --- | --- |
| System folders | Developer definitions in `Model.Admin.folders` | Only the operation explicitly supported by the destination |
| Categories | Model relationships selected by `Model.Admin.categories` | Changes shared business data |
| My Folders | Private folders enabled by `Model.Admin.personal_folders` | Adds a private association only |

## System folders

The proposed module `erp.admin.folders` defines the `Folder` class and the
`folder` decorator function. Each model owns its system folder registry
through its Admin instrument. Actions reuse that registry and views control
placement and visibility.

### The Folder class

A `Folder` instance describes one system folder. It holds the metadata
needed to display the entry and determine what happens when a user selects
it. For example, Inactive describes a filter, while Drafts identifies a
provider. Neither instance holds query results or a user's selection.

| Proposed metadata | Meaning |
| --- | --- |
| Key | Stable identifier unique within the model's folder registry, independent of field names and translated captions |
| Caption and icon | Localizable display name and optional icon |
| Filter | Condition applied to the action's ordinary records |
| Provider | Registered source responsible for loading and operating on an alternative dataset |
| Children | Ordered list of nested folders for a navigation group |
| Drop operation | Optional server-side operation explicitly allowed for this destination |

For the initial design, each entry selects exactly one of filter, provider
or children. Reject duplicate keys, unresolved providers and invalid field
references during model preparation. Report the model and offending key.
Use declaration order for display. Disable drops by default.

### The folder decorator and registry

The `folder` function is a decorator that registers a `Folder` instance
in the target model's `Model.Admin.folders` dictionary. Its type is
`dict[str, Folder]`. The dictionary itself is the registry.

| Registry element | Contract |
| --- | --- |
| Owner | The target model's Admin instrument |
| Key | The folder's stable string identifier, independent of its translated caption |
| Value | The corresponding `Folder` instance |
| Order | Dictionary insertion order determines the default display order |

For example, registering Inactive under the key `inactive` lets every
action for that model retrieve the same definition by key. A second model
can reuse that key for its own definition. Within one model, a duplicate
registration must report a conflict and preserve the original entry.

A model that inherits folders must have its own dictionary before additional
registrations are applied. Registering a folder on a child must leave the
parent and sibling registries unchanged. Category values and personal folders
are loaded separately and never registered by this decorator.

The decorator's call signature and the role of the decorated callable
remain open for API review.

### Example decisions for a customer list

| Folder | What the user sees | Behavior |
| --- | --- | --- |
| Active | Active customers | Default selection |
| Inactive | Inactive customers | Replaces the active selection |
| Starred | Customers starred by the current user | Membership is personal |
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

Declare the relationships once per model. For example, a product can expose
its product category and a partner can expose its region and segment.
Each relationship produces a separate tree. Use the related model's
hierarchy where available and a flat list otherwise.

Only enable assignment for writable relationships. Dropping onto a
single-valued category replaces the previous value. Dropping onto a
many-to-many category adds a membership and preserves the others.
Apply normal write permissions, validation and business rules.

## My Folders

Scope the hierarchy to the current user and model within the tenant.
Each action shows only associated records within its permitted dataset.
A user can place the same record in several folders. Repeating a drop
creates no duplicate membership.

Creating, renaming or deleting a personal folder affects only the owner's
organization. Removing a membership leaves the business record unchanged.
Deleting a folder never deletes its records. These operations must not
trigger business-record updates or change active status.

## Review scenarios

- A user opens Inactive from Customers and sees no suppliers.
- A saved draft with a missing required field reopens for editing. Promotion
  fails validation and leaves the draft intact.
- Two users open the same customer. A category change is visible to both
  users with access. A private folder assignment is visible only to its owner.
- After access is revoked, a personal folder reveals neither the record
  nor its presence in the count.
