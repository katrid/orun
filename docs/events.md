# Event registration, listeners and dispatch

**Proposed API.** The current [event module](../orun/events.py) supports
`add_listener()` and asynchronous dispatch. This page specifies the registry
and decorator behavior for Python and Orbital, including the two public
ways to dispatch an event.

| API | Responsibility |
| --- | --- |
| `register_event(name, event_class, *, override=False)` | Create and register an instance of the supplied event class. |
| `@event` or `@event('model.delete', event_type=ModelEvent)` | Bind a method by function name or explicit name, optionally specifying the event class. |
| `@model_delete` | Subscribe a listener to an existing event instance. |
| `@before(name)` | Register a handler before the decorated method executes. |
| `@after(name)` | Register a handler after the decorated method completes successfully. |
| `dispatch_event(name, sender, *args, **kwargs)` | Notify listeners by event name without calling a decorated method. |

## Register an event

The registry maps each exact event name to one shared instance of `Event`
or a subclass. Choose the event class before attaching listeners. Either
register it explicitly during module initialization or supply `event_type`
when the first method binds to that name.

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
`EventDecorator.__call__` accepts a function or an explicit name, plus
an optional `event_type` class.

```python
from collections.abc import Callable

class EventDecorator:
    def __call__(
        self,
        name_or_fn: str | Callable | None = None,
        event_type: type[Event] | None = None,
    ) -> Callable:
        ...
```

When given a function, bind it immediately using `fn.__name__`. When given
a string, return a decorator that binds the function under that exact name.
With only `event_type`, defer name resolution until the decorator receives
the function.

```python
class ExampleModel:
    @event('model.delete', event_type=ModelEvent)
    def delete(self):
        ...

    @event(event_type=ApprovalEvent)
    def approve(self):
        ...

    @event
    def refresh(self):
        ...
```

Here, `delete` reuses the previously registered `model.delete` instance.
The typed decorator on `approve` is equivalent to calling
`event(approve, event_type=ApprovalEvent)` on the undecorated function.
Its key is `approve`, just as with an unnamed
[Orbital event decorator](orbital/README.md#decorators-transactions-and-events).

### Event type resolution

- If the key exists, reuse the registered instance and its listeners.
  Supplying `event_type` never replaces an existing registration.
- If the key is missing and `event_type` is supplied, register an instance
  of that class. For example, `approve` creates `ApprovalEvent('approve')`.
- If both the entry and `event_type` are absent, register a plain `Event`.
  For example, `refresh` creates `Event('refresh')`. The default event
  exposes the method receiver as `event.sender`.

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

## Before and after handlers

An evented method provides two execution phases. Use `@before(name)` and
`@after(name)` to subscribe to those phases from any module.

Both decorators look up the same `Event` instance by its exact name in
`event_registry`. Register the specialized event before adding phase
handlers. Each instance maintains separate collections for the two phases.

```python
class Event:
    before_listeners: list[Callable]
    after_listeners: list[Callable]
```

These collections belong to each event instance. The decorators add the
function to the corresponding collection and return the original function.

```python
from orun.events import before, after

@before('model.delete')
def validate_deletion(event: ModelEvent):
    record = event.record
    ...

@after('model.delete')
def cleanup_folder_records(event: ModelEvent):
    record = event.record
    ...
```

Both handlers receive the event using its registered type. In this proposed
model event contract, `ModelEvent.record` exposes the same model instance
as `event.sender`.

The decorated method executes between the phases.

```mermaid
flowchart TD
    A["Call decorated method"] --> B["Before handlers"]
    B --> C["Original method"]
    C --> D["After handlers"]
    D --> E["Return method result"]
```

A failing before handler prevents the original method from executing.
After handlers run only if the original method completes successfully.
The decorated call preserves the original method's return value when
all handlers complete successfully.

The synchronous and asynchronous handler execution mechanism and the
placement of ordinary broadcast listeners relative to these phases remain
to be specified. The override restriction also applies when an event
already has before or after handlers.

## Dispatch an event

Use one of the following two paths for each occurrence. Both deliver the
same sender to listeners registered under the same event name.

### 1. Call the decorated method

```python
record.delete()
```

For the decorated `delete` method above, the wrapper dispatches
`model.delete` around the original method using the before and after
phases. The receiver (`self`) becomes
`event.sender`. The wrapper forwards the remaining positional and keyword
arguments to the event. Callers use the method's normal calling convention.

### 2. Call `dispatch_event` explicitly

```python
from orun.events import dispatch_event

async def notify_deleted(record):
    await dispatch_event('model.delete', record)
```

Use `dispatch_event(name, sender, *args, **kwargs)` when another code path
performs the operation. The helper looks up the registered event by its
exact name and dispatches it with the supplied sender and arguments.
Here, listeners receive `record` as `event.sender`. The helper only
notifies listeners. It never calls `record.delete()` or deletes a row.

Calling the helper for the same deletion already dispatched by the
decorated method would notify listeners twice.

The phase semantics of explicit dispatch remain open. This path has no
original method between the before and after phases.
