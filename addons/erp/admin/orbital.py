"""Admin resource declarations for Orbital. Install with default_registry(['erp.admin'])."""

from __future__ import annotations

from dataclasses import dataclass

from orun.orbital.parser import (
    CORE,
    Context,
    Extension,
    FormKind,
    Literal,
    NamedArgument,
    Node,
    OrbitalSyntaxError,
    Parser,
    Reference,
    SList,
    TokenKind,
    head_text,
    is_kind,
)

extension = Extension('erp.admin', requires=[CORE])
MENUITEM_BODY = extension.body('menuitem')


@dataclass(slots=True)
class MenuItem(Node):
    """A menu resource. An omitted label is inherited from the action at resolution time."""

    id: str
    label: Node | None
    kwargs: tuple[NamedArgument, ...]
    members: tuple[Node, ...]
    compile_error = 'declarations cannot be compiled as expressions'
    module_compile_error = 'menuitem declarations require an admin resource compiler'

    def option(self, key: str) -> Node | None:
        return next((kw.value for kw in self.kwargs if kw.name == key), None)

    @property
    def children(self) -> tuple[MenuItem, ...]:
        return tuple(member for member in self.members if isinstance(member, MenuItem))


@extension.form('menuitem', kind=FormKind.DECLARATION, bodies=[MENUITEM_BODY])
def menuitem(parser: Parser, form: SList, ctx: Context, decorators) -> MenuItem:
    """(menuitem id [label] [:key value ...] [member ...])"""
    items = form.items
    key = items[1] if len(items) > 1 else None
    if is_kind(key, TokenKind.STRING):
        # Existing fixture IDs can contain dots, which are path separators in Orbital.
        item_id = key.value
        if not item_id.strip():
            raise OrbitalSyntaxError('empty menuitem id', key.span)
    else:
        item_id = parser.expect_identifier(key, form, 'menuitem id')

    i = 2
    label = None
    if (
        i < len(items)
        and not is_kind(items[i], TokenKind.KEYWORD)
        and head_text(items[i]) not in parser.registry.members(MENUITEM_BODY)
    ):
        label = parser.parse_expression(items[i], ctx)
        i += 1

    # A keyword value can itself be a list. Consume whole pairs before parsing the body.
    start = i
    while i < len(items) and is_kind(items[i], TokenKind.KEYWORD):
        i += 2
    kwargs = parser.parse_named_arguments(items[start:i], ctx, form)
    for kw in kwargs:
        if kw.name == 'name':
            if label is not None:
                raise OrbitalSyntaxError('menuitem label already supplied before :name', kw.span)
            label = kw.value
        elif kw.name in ('action', 'parent'):
            value = kw.value
            if not (
                isinstance(value, Reference)
                or isinstance(value, Literal)
                and value.kind == TokenKind.STRING
                and value.value.strip()
            ):
                raise OrbitalSyntaxError(f':{kw.name} requires a reference or quoted id', value.span)

    if label is None and not any(kw.name == 'action' for kw in kwargs):
        raise OrbitalSyntaxError(f"menuitem '{item_id}' requires a label or :action", form.span)
    members = parser.parse_members(items[i:], MENUITEM_BODY)
    return MenuItem(item_id, label, kwargs, tuple(members), span=form.span)
