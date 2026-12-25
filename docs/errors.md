# Errors

When an RPC call fails, the response carries an `error` member instead of
`result`. Its content follows the `orun.api.ErrorInfo` protocol, a `TypedDict`
built by `orun.api.error_info(exc, model=None)`:

```json
{
  "jsonrpc": "2.0",
  "id": 1,
  "error": {
    "type": "ForeignKeyViolation",
    "title": "Invalid reference",
    "message": "The **vendor** selected in \"Vendor\" does not exist.",
    "constraint": "fk_db_messages_item__vendor_id",
    "model": "db_messages.item",
    "field": "vendor",
    "details": true,
    "user_doc_path": "/erp.core/errors/ForeignKeyViolation.md"
  }
}
```

## ErrorInfo

| Key | Type | Present | Content |
|-----|------|---------|---------|
| `type` | `str` | always | exception class name, e.g. `ForeignKeyViolation` |
| `title` | `str` | when the exception class has a docstring | short title of the error, see [Title](#title) |
| `message` | `str` | most errors | the message to show, in Markdown |
| `messages` | `list` or `dict` | `ValidationError`, `RPCError` | a list of messages, or field name → messages |
| `code` | any | `ValidationError`, `RPCError` | error code |
| `model` | `str` | when known | registered model name: the model that owns the violated constraint, otherwise the model being called |
| `field` | `str` | when known | the field of the violated constraint (foreign key, single-field unique, or the column of a NOT NULL error) |
| `constraint` | `str` | database errors | the constraint name, as the database reports it |
| `details` | `true`, `str` or `dict` | when the exception offers it | more about the error, or an action to take, see [Details](#details) |
| `user_doc_path` | `str` | when the exception declares it | path of the user document about the error, see [User document](#user-document) |

`message` and `messages` are Markdown. For how database constraint errors get a
friendly message, see [Constraints](constraints.md#friendly-error-messages).

## Title

`title` is a short, human-readable title for the error, such as
"Invalid reference". The client can use it as the heading of the error dialog,
above `message`.

It is the first line of the exception class's docstring:

```python
class ForeignKeyViolation(IntegrityError):
    """
    Invalid reference

    Raised when a statement violates a FOREIGN KEY constraint: ...
    """
```

- If the class has no docstring, the nearest base class with one is used. For
  example, a model's `DoesNotExist` gets "The requested object does not exist"
  from `ObjectDoesNotExist`.
- Python's built-in exceptions are skipped. A `ValueError` has no `title`,
  and neither does an exception whose classes have no docstring of their own.
- The title is translated with `gettext`. Docstrings aren't extracted by
  `makemessages`, so add each new title to `_ERROR_TITLES` in `orun/api.py` with
  `gettext_noop`, and to the translation catalogs.

To give your own exception a title, start its docstring with it:

```python
class OrderLocked(Exception):
    """Order locked"""
```

## User document

`error_info()` copies the exception's `user_doc_path` attribute into the RPC
error when it is a non-empty string. The admin client uses this path to show
the help page in a tooltip on the error notification.

The path has the form `/<module>/<path>/<file>.md`, where the module is the
installed app name. Append it to `/admin/api/docs` to fetch the document.
For example, `ValidationError` uses `/erp.core/errors/ValidationError.md`,
which the client fetches from `/admin/api/docs/erp.core/errors/ValidationError.md`.

An exception class declares it:

```python
class OrderLocked(Exception):
    """Order locked"""

    user_doc_path = '/sale/errors/OrderLocked.md'
```

- Subclasses inherit it, and can set their own path, or `None` for no document.
- The server doesn't check that the module is installed or that the file exists.
  Add the document together with the attribute.

## Details

`details` gives the user something beyond the message: more information about the
error (a technical explanation, for example), or an action to take (for example,
going to the record that caused it). It has three forms:

| Value | Client behaviour |
|-------|------------------|
| `true` | The details are not in the response. The client calls the `admin_get_error_details` RPC to fetch them, for example when the user asks to see them. |
| a string | The details are in the response. The client shows them as **plain text**: not rendered as Markdown or HTML, with line breaks kept. |
| `{"intent": str, "args": list}` | An action the client offers (an `orun.api.ErrorIntent`). See [Intents](#intents). |

When `details` is missing, there is nothing more to show.

### Offering details from an exception

`error_info()` copies the `details` attribute of the exception. Any exception
can set it:

```python
class ImportFailed(Exception):
    def __init__(self, message, log: str):
        super().__init__(message)
        self.details = log  # sent as plain text


class ReportFailed(Exception):
    details = True  # the client fetches the details with admin_get_error_details


class OrderLocked(Exception):
    def __init__(self, order):
        super().__init__(f'Order **{order.pk}** is locked.')
        # the client offers to go to the order
        self.details = {'intent': 'open-record', 'args': ['sale.order', order.pk]}
```

Only these values are sent:

- `True`;
- a non-empty string;
- a dict with a non-empty `intent` string and, optionally, `args` as a list or
  tuple. A tuple is sent as a list, and a missing `args` is sent as `[]`.

Any other value (`None`, `False`, an empty string, a malformed dict, another type)
leaves `details` out of the response.

### Intents

An intent tells the client what it can do about the error. `intent` names the
action and `args` holds its arguments, which must be JSON-serializable:

```json
{
  "type": "OrderLocked",
  "message": "Order **42** is locked.",
  "details": {"intent": "open-record", "args": ["sale.order", 42]}
}
```

The client decides which intents it supports and how to present them, for
example as a button next to the message. It should ignore an intent it doesn't
know and still show the message.

No intent names are defined yet. `open-record` (go to a record in the admin
interface, with `args` set to the model name and the record id) is only the
example used on this page.

### Client (oui.js)

The admin client is expected to handle `details` like this:

1. Show `message` (Markdown), or `messages`, as today.
2. If `details` is a string, offer a way to show it, and display it as plain text
   (for example with `textContent`, never `innerHTML`).
3. If `details` is `true`, offer a way to show details. When the user asks for
   them, call the `admin_get_error_details` RPC and display the result as plain
   text.
4. If `details` is an object, look up its `intent`. If the client supports it,
   offer the action (for example, a button that opens the record) and run it with
   `args`. Otherwise, ignore it.

> **Not implemented yet.** The client side is not implemented: oui.js doesn't
> read `details` yet, and no intents are defined. The `admin_get_error_details`
> RPC doesn't exist on the server yet either. Its arguments, and how the server finds the details of a past
> error, are still to be defined. Following the other `admin_*` methods, it would
> be called on the service of the model named in `model`.
