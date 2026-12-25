# Event registration and listeners

**Proposed API.** The current [event module](../orun/events.py) supports
`add_listener()` and asynchronous dispatch. This page specifies the registry
and decorator behavior for Python and Orbital.

## Register an event

The registry maps each exact event name to one shared instance of `Event`
or a subclass. Declare specialized events during module initialization,
before binding methods or registering listeners that use them.

```python
from orun.events import Event, event, event_registry
from orun.db.models.events import ModelEvent

model_delete = event('model.delete', ModelEvent)
assert event_registry['model.delete'] is model_delete
```

The registry type is `dict[str, Event]`. The public `event` object is an
instance of `EventDecorator`. Its declaration interface is equivalent to
the following signature.

```python
def __call__(
    self,
    name: str,
    event_class: type[Event] = Event,
    *,
    override: bool = False,
) -> Event:
    ...
```

`EventDecorator.__call__` owns registration. Constructing `Event(name)`
directly initializes a standalone instance and leaves the registry unchanged.

### Duplicate declarations

| Existing entry | `override=False` (default) | `override=True` |
| --- | --- | --- |
| None | Create and register | Create and register |
| No listeners | Raise `ValueError` | Replace with a new instance |
| Has listeners | Raise `ValueError` | Raise `ValueError` |

The duplicate check applies even when both declarations specify the same
class. A rejected declaration leaves the original instance and listeners
intact. Perform replacements before other code retains a reference to the
event. Existing references still point to the old instance.

```python
class ApprovalEvent(Event):
    pass

event('sale.order.approve')
approval = event('sale.order.approve', ApprovalEvent, override=True)
assert event_registry['sale.order.approve'] is approval
```

## Resolve a method's event

Binding a method looks up an event by its explicit qualified name or, when
omitted, by the function's name (`fn.__name__`). For example, an unnamed
[Orbital event decorator](orbital/README.md#decorators-transactions-and-events)
on `approve` uses the key `approve`.

- If the key exists, reuse the registered instance and its listeners.
- If the key is missing, create and register a plain `Event` under that key.
  The default event exposes the method receiver as `event.sender`.

Only an explicit declaration triggers the duplicate rules. To subscribe
to an existing event by name, use `event_registry[name]`.

## Subscribe a listener

Calling the event instance as a decorator invokes `Event.__call__(fn)`.
It delegates to `self.add_listener(fn)` and returns the original function.
Registration does not dispatch the event.

```python
@model_delete
async def cleanup_folder_records(event: ModelEvent):
    record = event.sender
    # Remove this record's folder associations here.
```

The decorator above is equivalent to calling
`model_delete.add_listener(cleanup_folder_records)` once. Other modules can
use `@event_registry['model.delete']` to subscribe to the same instance.
Listeners follow the existing coroutine requirement. Use `add_listener()`
directly for options such as `weak=True` or `once=True`.

The publisher calls `await model_delete.dispatch(record)` to notify listeners.
The example illustrates the proposed contract. Registering an event alone
does not connect it to ORM deletion.
