# Model events

[ModelEvent](../../orun/db/models/events.py) specializes `Event` for
operations on a model instance. In a listener, use `event.sender` to
access the instance that triggered the operation.

## Bind an event to a model method

In this example, the invoice model already has `unit_price` and `amount`
fields. Place the imports at module level and the decorated method inside the
invoice class.

```python
from orun.db.models.events import ModelEvent
from orun.events import event

@event('invoice.calculate', event_type=ModelEvent)
def calculate(self, quantity):
    self.amount = self.unit_price * quantity
    return self.amount
```

The first binding creates a `ModelEvent` under the exact key
`invoice.calculate`. If the key already exists, the decorator reuses the
registered instance. To declare the type before importing the model, call
`register_event('invoice.calculate', ModelEvent)` once during initialization.
Register listeners after the key exists.

## Validate the input and observe the result

```python
from orun.events import after, before, event_registry

@before('invoice.calculate')
def validate_quantity(event: ModelEvent):
    quantity = event.args[0] if event.args else event.kwargs['quantity']
    if quantity <= 0:
        raise ValueError('Quantity must be positive')

@after('invoice.calculate')
def check_amount(event: ModelEvent):
    if event.sender.amount < 0:
        raise ValueError('Invoice amount cannot be negative')

@event_registry['invoice.calculate']
async def log_amount(event: ModelEvent):
    print(event.sender.amount)
```

Calling `invoice.calculate(quantity=3)` runs validation, computes the amount,
checks it and then broadcasts to ordinary listeners. The caller receives
the method's return value. If validation raises, the method never runs.
An exception in an after handler prevents the broadcast. The event wrapper
does not undo changes already made by the method.

Ordinary listeners must be coroutine functions. When an event has asynchronous
listeners, call its synchronous method outside a running event loop or use
an asynchronous method and await it.

## What handlers receive

| Attribute | Meaning |
| --- | --- |
| `event.name` | The registry key, here `invoice.calculate`. |
| `event.sender` | The method receiver or the sender supplied to explicit dispatch. |
| `event.args`, `event.kwargs` | Positional and keyword arguments, excluding the sender. |

`ModelEvent` inherits `Event.dispatch(sender=None, *args, **kwargs)`.
The sender is a model instance or `None`. Additional arguments are available
on the listener context. Although `ModelEvent` declares a
`model` annotation, dispatch does not populate it. Use `type(event.sender)`
when the sender is present.

## Broadcast explicitly

If another operation has already calculated the amount, it can notify
ordinary listeners directly.

```python
from orun.events import dispatch_event

async def notify_calculated(invoice, quantity):
    await dispatch_event('invoice.calculate', invoice, quantity=quantity)
```

This call skips the method and its before and after handlers. Use one
dispatch path per calculation to avoid duplicate notifications. Both paths
create a shallow copy of the registered event for each invocation, sharing
subscriptions while keeping the sender and arguments separate.

## ORM lifecycle

### Deletion events

**Proposed contract.** The current [model](../../orun/db/models/base.py)
and [deletion collector](../../orun/db/models/deletion.py) do not yet
emit these events. Registering a listener alone does not enable them.

Use `model.delete` for business rules tied to a direct `record.delete()`
call. Use `model.delete.bulk` for cleanup that must cover every record
deleted through the ORM. **Bulk includes batches of one.** The entry point
determines whether the individual method runs.

| Successful operation | `model.delete` | `model.delete.bulk` |
| --- | --- | --- |
| `record.delete()` | Once for the record | One batch for that record |
| `queryset.delete()` matching one record | No | One batch containing that ID |
| `queryset.delete()` matching many records | No | Once per nonempty batch per model |
| Related records removed by an ORM cascade | No individual call for those records | Separate batches for each affected model |
| Queryset matching no records | No | No |
| Direct SQL outside the ORM | No | No |

For example, deleting one order with `order.delete()` invokes
`model.delete` for the order. If the collector also deletes three lines
in one batch, it emits two bulk notifications, one for the order and one
for the three lines. A folder cleanup listener should subscribe only to
`model.delete.bulk` to avoid processing the order twice.

### Bulk deletion payload and timing

The proposed `BulkDeleteEvent` exposes the affected model class as
`event.sender` and a tuple of deleted primary keys as `event.ids`.
The individual `ModelEvent` exposes the record instance as `event.sender`.
The registry matches these names independently.

The collector must preserve the IDs before clearing instance primary keys
and notify listeners after each successful deletion batch, inside the same
transaction. A listener failure must roll back the deletion. Fast deletion
paths must also capture the affected IDs when bulk listeners are present.

For an `@after('model.delete.bulk')` handler to run, the collector must
bind the batch operation to the event or explicitly run its after phase.
The current `dispatch_event()` helper only broadcasts to ordinary listeners.
See the [event dispatch guide](../events.md).
