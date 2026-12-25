import asyncio
import gc
import weakref
from unittest import IsolatedAsyncioTestCase
from unittest.mock import Mock, patch

from orun.events import (
    Event, after, before, dispatch_event, event, event_registry, register_event,
)


class InvoiceEvent(Event):
    pass


class TestEvent(IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict(event_registry, clear=True))

    def test_after_model_delete_with_explicit_binding(self):
        from orun.db.models.base import Model
        from orun.db.models.events import ModelEvent

        # Model.delete is not yet decorated in the ORM.
        delete = event('model.delete', event_type=ModelEvent)(Model.delete)
        record = Mock(spec=Model, pk=42)
        calls = []
        record.after_delete.side_effect = lambda: calls.append('after_delete')

        @after('model.delete')
        def on_deleted(ctx):
            self.assertIsInstance(ctx, ModelEvent)
            self.assertIs(ctx.sender, record)
            self.assertEqual(ctx.name, 'model.delete')
            calls.append('handler')

        with patch('orun.db.models.base.Collector') as collector:
            result = (1, {'example': 1})
            collector.return_value.delete.return_value = result
            self.assertIs(delete(record, using='default'), result)
            self.assertEqual(calls, ['after_delete', 'handler'])

            calls.clear()
            collector.return_value.delete.side_effect = RuntimeError('delete failed')
            with self.assertRaisesRegex(RuntimeError, 'delete failed'):
                delete(record, using='default')
            self.assertEqual(calls, [])

    async def test_event(self):
        event = Event('test.event')

        hit_counter = 0
        async def _event_listener1(e: Event):
            self.assertEqual(e.name, 'test.event')
            nonlocal hit_counter
            hit_counter += 1

        event.add_listener(_event_listener1)
        await event.dispatch()

        async def _event_listener2(e: Event):
            self.assertEqual(e.name, 'test.event')
            nonlocal hit_counter
            hit_counter += 1

        event.add_listener(_event_listener2, once=True)
        await event.dispatch()
        self.assertEqual(hit_counter, 3)
        await event.dispatch()
        self.assertNotIn(_event_listener2, event.listeners)
        self.assertEqual(hit_counter, 4)

    async def test_weak_listener(self):
        event = Event('test.event')

        hit_counter = 0
        async def _weak_listener(e: Event):
            self.assertEqual(e.name, 'test.event')
            nonlocal hit_counter
            hit_counter += 1

        event.add_listener(_weak_listener, weak=True)
        self.assertEqual(len(event.listeners), 1)
        self.assertIsInstance(next(iter(event.listeners)), weakref.ref)
        await event.dispatch()
        self.assertEqual(hit_counter, 1)

        # drop the only strong reference; the dead weakref must be skipped and removed
        del _weak_listener
        gc.collect()
        await event.dispatch()
        self.assertEqual(hit_counter, 1)
        self.assertEqual(len(event.listeners), 0)

    async def test_invoice_event(self):
        class Invoice:
            unit_price = 100.01
            qty = 10

            @event('invoice.calculated', event_type=InvoiceEvent)
            async def calculate(self):
                self.amount = round(self.unit_price * self.qty, 2)
                return self.amount

        invoice = Invoice()
        seen = []

        @event_registry['invoice.calculated']
        async def calculated(ctx):
            self.assertIsInstance(ctx, InvoiceEvent)
            self.assertIs(ctx.sender, invoice)
            self.assertEqual(ctx.sender.unit_price, 100.01)
            self.assertEqual(ctx.sender.qty, 10)
            seen.append(ctx.sender.amount)

        self.assertEqual(await invoice.calculate(), 1000.1)
        self.assertEqual(seen, [1000.1])

    def test_registration_and_override(self):
        original = register_event('invoice.save', Event)
        with self.assertRaises(ValueError):
            register_event('invoice.save', InvoiceEvent)
        self.assertIs(event_registry['invoice.save'], original)
        replacement = register_event('invoice.save', InvoiceEvent, override=True)
        self.assertIsInstance(replacement, InvoiceEvent)
        self.assertIs(event_registry['invoice.save'], replacement)
        with self.assertRaises(TypeError):
            register_event('invalid', object)

    def test_subscriptions_prevent_replacement(self):
        async def listener(ctx):
            pass

        for name in ('ordinary', 'before', 'after'):
            with self.subTest(name=name):
                original = register_event(name, Event)
                subscribe = {'ordinary': original, 'before': before(name), 'after': after(name)}
                self.assertIs(subscribe[name](listener), listener)
                with self.assertRaises(ValueError):
                    register_event(name, InvoiceEvent, override=True)
                self.assertIs(event_registry[name], original)

    def test_decorator_resolution(self):
        existing = register_event('invoice.save', InvoiceEvent)

        class Invoice:
            @event
            def refresh(self):
                return 1

            @event(event_type=InvoiceEvent)
            def approve(self):
                pass

            @event('invoice.save', event_type=Event)
            def save(self):
                pass

        self.assertIs(type(event_registry['refresh']), Event)
        self.assertIsInstance(event_registry['approve'], InvoiceEvent)
        self.assertIs(event_registry['invoice.save'], existing)
        self.assertEqual(Invoice().refresh(), 1)

    def test_sync_method_with_async_listener(self):
        calls = []

        @event
        def save(sender, value, *, force):
            calls.append('body')
            return value

        @before('save')
        def validate(ctx):
            calls.append('before')

        @after('save')
        async def saved(ctx):
            calls.append('after')

        @event_registry['save']
        async def broadcast(ctx):
            self.assertIs(ctx.sender, self)
            self.assertEqual(ctx.args, (7,))
            self.assertEqual(ctx.kwargs, {'force': True})
            calls.append('listener')

        self.assertEqual(save(self, 7, force=True), 7)
        self.assertEqual(calls, ['before', 'body', 'after', 'listener'])

    def test_failure_skips_remaining_phases(self):
        calls = []

        @event
        def save(sender, allowed):
            calls.append('body')
            raise RuntimeError

        @before('save')
        def validate(ctx):
            if not ctx.args[0]:
                raise ValueError

        @after('save')
        def saved(ctx):
            calls.append('after')

        with self.assertRaises(ValueError):
            save(self, False)
        self.assertEqual(calls, [])
        with self.assertRaises(RuntimeError):
            save(self, True)
        self.assertEqual(calls, ['body'])

    async def test_explicit_dispatch_only_broadcasts(self):
        @event('invoice.save', event_type=InvoiceEvent)
        async def save(sender):
            self.fail('Explicit dispatch called the method')

        @before('invoice.save')
        @after('invoice.save')
        def phase(ctx):
            self.fail('Explicit dispatch ran a method phase')

        seen = []

        @event_registry['invoice.save']
        async def listener(ctx):
            seen.append(ctx)

        await dispatch_event('invoice.save', self, 42, force=True)
        ctx, = seen
        self.assertIsInstance(ctx, InvoiceEvent)
        self.assertIs(ctx.sender, self)
        self.assertEqual(ctx.args, (42,))
        self.assertEqual(ctx.kwargs, {'force': True})

    async def test_concurrent_calls_keep_their_own_context(self):
        seen = []

        @event
        async def process(sender, value):
            await asyncio.sleep(0)
            return value

        @before('process')
        async def capture(ctx):
            seen.append(ctx)

        senders = [object(), object()]
        results = await asyncio.gather(process(senders[0], 1), process(senders[1], 2))
        self.assertEqual(results, [1, 2])
        self.assertCountEqual([(e.sender, e.args) for e in seen],
                              [(senders[0], (1,)), (senders[1], (2,))])

    def test_recursive_dispatch(self):
        seen = []

        @event
        def process(sender, depth):
            if depth:
                process(sender, depth - 1)

        @after('process')
        def capture(ctx):
            seen.append(ctx.args[0])

        process(self, 2)
        self.assertEqual(seen, [0, 1, 2])

    async def test_sync_method_rejects_running_loop_before_mutation(self):
        @event
        def save(sender):
            self.fail('Method executed before detecting the running loop')

        @event_registry['save']
        async def listener(ctx):
            pass

        with self.assertRaises(RuntimeError):
            save(self)

    async def test_weak_bound_method_and_once_across_dispatches(self):
        registered = register_event('changed', Event)
        seen = []

        class Observer:
            async def changed(self, ctx):
                seen.append(ctx.sender)

        async def once(ctx):
            seen.append('once')

        observer = Observer()
        registered.add_listener(observer.changed, weak=True)
        registered.add_listener(once, once=True)
        await dispatch_event('changed', 1)
        self.assertCountEqual(seen, [1, 'once'])
        await dispatch_event('changed', 2)
        self.assertEqual(seen[-1], 2)
        del observer
        gc.collect()
        await dispatch_event('changed', 3)
        self.assertEqual(len(seen), 3)
        self.assertFalse(registered.listeners)

    async def test_direct_dispatch_isolates_sender_and_arguments(self):
        changed = InvoiceEvent('changed')
        seen = []

        @changed
        async def capture(ctx):
            await asyncio.sleep(0)
            seen.append((ctx.sender, ctx.args, ctx.kwargs))

        await asyncio.gather(
            changed.dispatch('first', 1, force=True),
            changed.dispatch('second', 2, force=False),
        )
        self.assertCountEqual(seen, [
            ('first', (1,), {'force': True}),
            ('second', (2,), {'force': False}),
        ])
        self.assertIsNone(changed.sender)

    async def test_specialized_dispatch_receives_method_arguments(self):
        calls = []

        class CustomEvent(Event):
            async def dispatch(self, sender=None, *args, **kwargs):
                calls.append((sender, args, kwargs))
                await super().dispatch(sender, *args, **kwargs)

        @event('invoice.send', event_type=CustomEvent)
        async def send(sender, number, *, urgent):
            return number

        await send(self, 1, urgent=True)
        await dispatch_event('invoice.send', self, 2, urgent=False)
        self.assertEqual(calls, [
            (self, (1,), {'urgent': True}),
            (self, (2,), {'urgent': False}),
        ])
