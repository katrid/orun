"""
A small Orbital extension used by the tests: a ``menu`` declaration whose body
holds ``item`` members (its own form) and ``let`` bindings (a core form)::

    (menu sales "Sales"
        (let sequence 10)
        (@visible)
        (item orders "Orders" :action #sale-order))
"""
from dataclasses import dataclass

from orun.orbital.parser import Extension, FormKind, Node, NamedArgument, OrbitalSyntaxError

extension = Extension('test_orbital.sample_extension')


@dataclass(slots=True)
class Menu(Node):
    name: str
    label: Node
    members: tuple


@dataclass(slots=True)
class Item(Node):
    name: str
    label: Node
    kwargs: tuple[NamedArgument, ...]
    decorators: tuple


extension.body('menu')
extension.allow('menu', 'let')


@extension.form('menu', kind=FormKind.DECLARATION)
def menu(parser, form, ctx, decorators):
    if len(form.items) < 3:
        raise OrbitalSyntaxError("malformed 'menu'; expected (menu name label member...)", form.span)
    name = parser.expect_identifier(form.items[1], form, 'menu name')
    label = parser.parse_expression(form.items[2], ctx)
    return Menu(name, label, tuple(parser.parse_members(form.items[3:], 'menu')), span=form.span)


@extension.form('item', kind=FormKind.MEMBER, decoratable=True, bodies=['menu'])
def item(parser, form, ctx, decorators):
    name = parser.expect_identifier(form.items[1] if len(form.items) > 1 else None, form, 'item name')
    if len(form.items) < 3:
        raise OrbitalSyntaxError(f"item '{name}' requires a label", form.span)
    label = parser.parse_expression(form.items[2], ctx)
    kwargs = parser.parse_named_arguments(form.items[3:], ctx, form)
    return Item(name, label, kwargs, decorators, span=form.span)
