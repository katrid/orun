# Model events

[ModelEvent](../../orun/db/models/events.py) specializes `Event` for
operations on a model instance. In a listener, use `event.record` to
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
    if event.record.amount < 0:
        raise ValueError('Invoice amount cannot be negative')

@event_registry['invoice.calculate']
async def log_amount(event: ModelEvent):
    print(event.record.amount)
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
| `event.record` | A read-only property inherited from `Event` that returns `event.sender`. |
| `event.args`, `event.kwargs` | Positional and keyword arguments, excluding the sender. |

`ModelEvent.dispatch(sender)` accepts a model instance or `None`. It sets
`sender` and delegates to the base event. Although `ModelEvent` declares a
`model` annotation, dispatch does not populate it. Use `type(event.record)`
when the record is present.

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

Registering `model.delete` alone does not connect it to
[`Model.delete()`](../../orun/db/models/base.py). The ORM must explicitly
dispatch the event or decorate the method. See the
[event registration and dispatch guide](../events.md) for the general API.
