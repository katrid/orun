# Event registration and listeners

**Proposed API.** The current [event module](../orun/events.py) supports
`add_listener()` and asynchronous dispatch. This page specifies the registry
and decorator behavior for Python and Orbital.

| API | Responsibility |
| --- | --- |
| `register_event(name, event_class, *, override=False)` | Create and register an instance of the supplied event class. |
| `@event` or `@event('model.delete')` | Bind a method to an event by function name or explicit name. |
| `@model_delete` | Subscribe a listener to an existing event instance. |

## Register an event

The registry maps each exact event name to one shared instance of `Event`
or a subclass. Declare specialized events during module initialization,
before binding methods or registering listeners that use them.

```python
from orun.events import Event, event, event_registry, register_event
from orun.db.models.events import ModelEvent

model_delete = register_event('model.delete', ModelEvent)
assert event_registry['model.delete'] is model_delete
```

The registry type is `dict[str, Event]`. Pass the class to `register_event`.
It constructs `event_class(name)`, stores the instance under `name` and
returns that instance.

```python
def register_event(
    name: str,
    event_class: type[Event],
    *,
    override: bool = False,
) -> Event:
    ...
```

Constructing `Event(name)`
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

register_event('sale.order.approve', Event)
approval = register_event('sale.order.approve', ApprovalEvent, override=True)
assert event_registry['sale.order.approve'] is approval
```

## Resolve a method's event

The public `event` object is an instance of `EventDecorator`.
`EventDecorator.__call__` accepts either a function or a string.

- With `@event`, Python passes the function directly. Use `fn.__name__`
  as the registry key and return the decorated function.
- With `@event('model.delete')`, Python passes the name first. Return a
  decorator that binds the function using that exact key.

```python
class ExampleModel:
    @event('model.delete')
    def delete(self):
        ...

    @event
    def approve(self):
        ...
```

Here, `delete` binds to the previously registered `ModelEvent` instance.
The key for `approve` is `approve`, just as with an unnamed
[Orbital event decorator](orbital/README.md#decorators-transactions-and-events).

Both forms follow the same lookup rules.

- If the key exists, reuse the registered instance and its listeners.
- If the key is missing, create and register a plain `Event` under that key.
  The default event exposes the method receiver as `event.sender`.

Only `register_event` checks for duplicate declarations and accepts `override`.
To subscribe to an existing event by name, use `event_registry[name]`.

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
