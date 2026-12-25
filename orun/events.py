"""Named method events and asynchronous broadcast listeners."""

import asyncio
import inspect
import weakref
from copy import copy
from functools import wraps
from typing import Callable


class Event:
    validate_var_keyword = False
    name: str
    args: tuple | None
    kwargs: dict | None

    def __init__(self, name: str):
        self.name = name
        self.listeners = set()
        self.once = set()
        self.before_listeners: list[Callable] = []
        self.after_listeners: list[Callable] = []
        self.sender = None
        self.args = None
        self.kwargs = None

    def __call__(self, fn: Callable) -> Callable:
        self.add_listener(fn)
        return fn

    @property
    def record(self):
        return self.sender

    def _invocation(self, sender, args, kwargs):
        # Share subscriptions, but isolate nested and concurrent calls.
        invocation = copy(self)
        invocation._bound = True
        invocation.sender = sender
        invocation.args = args
        invocation.kwargs = kwargs
        return invocation

    def add_listener(self, listener: Callable, weak=False, once=False):
        # Validate that receiver accepts **kwargs
        if self.validate_var_keyword:
            sig = inspect.signature(listener)
            if not any(param.kind == inspect.Parameter.VAR_KEYWORD for param in sig.parameters.values()):
                raise TypeError(f'Receiver {listener.__name__} must accept **kwargs parameter')
        if not inspect.iscoroutinefunction(listener):
            raise TypeError(f'Receiver {listener.__name__} must be a coroutine function')
        if weak:
            listener = weakref.WeakMethod(listener) if inspect.ismethod(listener) else weakref.ref(listener)
        if once:
            self.once.add(listener)
        self.listeners.add(listener)

    async def dispatch(self, *args, **kwargs):
        if not getattr(self, '_bound', False) or args or kwargs:
            self.args = args
            self.kwargs = kwargs
        await self._notify()

    async def _publish(self):
        # ModelEvent.dispatch accepts only the sender. The method arguments
        # are already available on this invocation.
        if type(self).dispatch is Event.dispatch:
            await self._notify()
        elif self.args or self.kwargs:
            try:
                inspect.signature(self.dispatch).bind(self.sender, *self.args, **self.kwargs)
            except TypeError:
                await self.dispatch(self.sender)
            else:
                await self.dispatch(self.sender, *self.args, **self.kwargs)
        else:
            await self.dispatch(self.sender)

    async def _notify(self):
        for listener in self.listeners.copy():
            if listener not in self.listeners:
                continue
            if listener in self.once:
                self.once.discard(listener)
                self.listeners.discard(listener)
            # Check if it's a weakref and if it's alive
            if isinstance(listener, weakref.ref):
                r = listener()
                if r is None:
                    self.listeners.discard(listener)
                    continue
            else:
                r = listener

            await r(self)


event_registry: dict[str, Event] = {}


def register_event(name: str, event_class: type[Event], *, override: bool = False) -> Event:
    if not isinstance(event_class, type) or not issubclass(event_class, Event):
        raise TypeError('event_class must be an Event subclass')
    current = event_registry.get(name)
    if current is not None:
        if not override:
            raise ValueError(f'Event {name!r} is already registered')
        if current.listeners or current.before_listeners or current.after_listeners:
            raise ValueError(f'Cannot replace event {name!r} with registered listeners')
    instance = event_class(name)
    event_registry[name] = instance
    return instance


def _subscribe(handlers):
    def subscribe(fn):
        handlers.append(fn)
        return fn
    return subscribe


def before(name: str):
    return _subscribe(event_registry[name].before_listeners)


def after(name: str):
    return _subscribe(event_registry[name].after_listeners)


async def dispatch_event(name: str, sender, *args, **kwargs):
    """Broadcast only. Method phases require a decorated method call."""
    invocation = event_registry[name]._invocation(sender, args, kwargs)
    await invocation._publish()


async def _run_handlers(handlers, invocation):
    for handler in handlers:
        result = handler(invocation)
        if inspect.isawaitable(result):
            await result


def _run_sync(handlers, invocation):
    for handler in handlers:
        result = handler(invocation)
        if inspect.isawaitable(result):
            if inspect.iscoroutine(result):
                result.close()
            raise TypeError('Declare asynchronous event handlers with async def')


class EventDecorator:
    def __call__(
        self,
        name_or_fn: str | Callable | None = None,
        event_type: type[Event] | None = None,
    ) -> Callable:
        if name_or_fn is not None and not isinstance(name_or_fn, str) and not callable(name_or_fn):
            raise TypeError('Expected an event name or function')
        if event_type is not None and (
            not isinstance(event_type, type) or not issubclass(event_type, Event)
        ):
            raise TypeError('event_type must be an Event subclass')

        def decorate(fn):
            name = name_or_fn if isinstance(name_or_fn, str) else fn.__name__
            if name not in event_registry:
                register_event(name, Event if event_type is None else event_type)
            return self._wrap(fn, name)

        if callable(name_or_fn):
            return decorate(name_or_fn)
        return decorate

    @staticmethod
    def _wrap(fn, name):
        if inspect.iscoroutinefunction(fn):
            @wraps(fn)
            async def async_wrapper(sender, /, *args, **kwargs):
                ctx = event_registry[name]._invocation(sender, args, kwargs)
                await _run_handlers(ctx.before_listeners, ctx)
                result = await fn(sender, *args, **kwargs)
                await _run_handlers(ctx.after_listeners, ctx)
                await ctx._publish()
                return result

            return async_wrapper

        @wraps(fn)
        def wrapper(sender, /, *args, **kwargs):
            registered = event_registry[name]
            if not (registered.before_listeners or registered.after_listeners or registered.listeners):
                return fn(sender, *args, **kwargs)
            ctx = registered._invocation(sender, args, kwargs)
            phases = (*ctx.before_listeners, *ctx.after_listeners)
            if ctx.listeners or any(inspect.iscoroutinefunction(h) for h in phases):
                # Fail before modifying data if the caller already owns the loop.
                try:
                    asyncio.get_running_loop()
                except RuntimeError:
                    pass
                else:
                    raise RuntimeError('Use an async event method or run this sync method in a worker')
                with asyncio.Runner() as runner:
                    runner.run(_run_handlers(ctx.before_listeners, ctx))
                    result = fn(sender, *args, **kwargs)
                    runner.run(_run_handlers(ctx.after_listeners, ctx))
                    runner.run(ctx._publish())
                    return result
            _run_sync(ctx.before_listeners, ctx)
            result = fn(sender, *args, **kwargs)
            _run_sync(ctx.after_listeners, ctx)
            return result

        return wrapper


event = EventDecorator()
