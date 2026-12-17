import inspect
from typing import Callable
from functools import partial, wraps
import builtins

from orun.http import HttpRequest
from orun.http.response import HttpResponseBase
from orun.db.models.base import ModelBase, Model
from orun.core.exceptions import RPCError, ValidationError, ObjectDoesNotExist


class RecordProxy:
    def __init__(self, model, iterable=None, env=None):
        self.__dict__['env'] = env
        self.__dict__['__model__'] = model
        self.__dict__['__instance__'] = iterable

    def __iter__(self):
        if self.__instance__ is None:
            return []
        return iter(self.__instance__)

    def __getitem__(self, item):
        return self.__instance__[item]

    def __setitem__(self, key, value):
        self.__instance__[key] = value

    def __getattr__(self, item):
        return getattr(self.__instance__, item)

    def __setattr__(self, key, value):
        setattr(self.__instance__, key, value)

    def __call__(self, *args, **kwargs):
        return self.__instance__.__call__(self.env, *args, **kwargs)


def _register_method(fn, meth_name, pass_request=None, alters_data=False):
    if pass_request is None and 'request' in fn.__annotations__:
        pass_request = True
    fn.exposed = True
    fn.pass_request = pass_request
    fn.alters_data = alters_data
    fn = builtins.classmethod(fn)
    fn.alters_data = alters_data
    fn.meth_name = meth_name
    fn.exposed = True
    fn.pass_request = pass_request
    return fn


def classmethod(name_or_fn=None, **kwargs) -> builtins.classmethod:
    if name_or_fn is None:
        return partial(classmethod, **kwargs)
    if callable(name_or_fn):
        name_or_fn.pass_request = None
        return _register_method(name_or_fn, name_or_fn.__name__, **kwargs)
    if isinstance(name_or_fn, str):
        return partial(_register_method, meth_name=name_or_fn)


def subaction(name: str):
    """
    Register a method (or classmethod/staticmethod) as a model subaction,
    stored in `Model._meta.subactions` and inherited by derived models.

    Usage::

        @api.subaction
        def approve(self): ...

        @api.subaction('send-mail')
        @api.classmethod
        def send_mail(cls, ids): ...

    Apply it as the outermost decorator.
    """
    # from orun.db.models.options import make_subaction

    # if name_or_fn is None or isinstance(name_or_fn, str):
    #     def decorator(fn):
    #         return make_subaction(fn, name_or_fn or _callable_name(fn))
    #     return decorator
    # return make_subaction(name_or_fn, _callable_name(name_or_fn))
    def decorator(fn):
        return fn
        fn.__subaction__ = name
    return decorator


def _callable_name(fn) -> str:
    return getattr(fn, '__func__', fn).__name__


def expose(fn: Callable):
    """
    Expose a function as a RPC method
    """
    pass


def method(*args, select=None, each=None, request=None, alters_data=False):

    def decorator(fn, meth_name=None):
        meth_name = meth_name or fn.__name__

        @wraps(fn)
        def wrapped(self, *args, **kwargs):
            if 'id' in kwargs and not args:
                args = kwargs.pop('id')
            if args:
                arg = args[0]
                args = args[1:]
                objs = None
                # simulate orm
                if inspect.isclass(self):
                    if select:
                        objs = self.select(*select)
                    else:
                        objs = self.select()
                single = False
                if isinstance(arg, list):
                    objs = objs.filter(pk__in=arg)
                else:
                    objs = objs.filter(pk=arg)
                    single = True
                if each or (each is None and not single):
                    return [fn(obj, *args, **kwargs) for obj in objs]
                elif single:
                    return fn(objs.first(), *args, **kwargs)
                else:
                    return fn(objs, *args, **kwargs)
            elif isinstance(self, Model):
                return fn(self, *args, **kwargs)

        return _register_method(wrapped, meth_name, pass_request=request, alters_data=alters_data)

    arg = args and args[0]
    if isinstance(arg, str):
        meth_name = arg
        return partial(decorator, meth_name=meth_name)
    elif callable(arg):
        meth_name = arg.__name__
        return decorator(arg, meth_name)
    return decorator


def onchange(*fields):
    def decorator(fn):

        def contribute_to_class(flds, cls, name: str):
            setattr(cls, name, fn)
            if not isinstance(flds, (tuple, list)):
                flds = [flds]
            for field in flds:
                if not isinstance(field, str):
                    field = field.name
                lst = cls._meta.field_change_event[field]
                if fn not in lst:
                    lst.append(fn)

        fn.contribute_to_class = partial(contribute_to_class, fields)
        return fn

    return decorator


def serialize(*args, **kwargs):
    def decorator(fn):
        fn.exposed = True

        @wraps(fn)
        def wrapped(*args, **kwargs):
            r = fn(*args, **kwargs)
            if r:
                r.__serialize__ = True
            return r
        return wrapped

    if args and callable(args[0]):
        return decorator(args[0])
    return decorator


class Endpoint:
    url: str = None
