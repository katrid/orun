"""
Orbe ORM forms for Orbital (``docs/orbital/grammar.md`` sections 15-16).

This module is the ``orun.orbital.models`` extension, installed by
:func:`orun.orbital.parser.default_registry`. It adds:

- ``(model name member...)``: declares a model with canonical identity ``name``.
- ``(extend #name member...)``: extends a registered model.
- ``(field name: type [default] :key value...)``: an ORM field, valid in model bodies.
- ``(join source ... select ...)``: the ORM query expression.

A ``model`` body accepts every ``type`` member (``let``, ``property``, ``fn``)
plus ``field``. The extension only builds the AST: resolving references,
validating field types and metadata, and creating ORM models belong to the ORM
compiler.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from orun.orbital.parser import (
    CORE, Atom, Context, Decorator, Extension, FormKind, Function, Let, NamedArgument, Node,
    OrbitalSyntaxError, Parser, Property, Reference, SExpr, SList, TokenKind, TypeExpression,
    head_text, is_kind, is_symbol, split_named,
)

__all__ = [
    'Field', 'ModelDefinition', 'ModelExtension', 'QuerySource', 'JoinClause', 'Ordering', 'Query',
    'MODEL_BODY', 'QUERY_CLAUSES', 'extension',
]

#: Name of the declaration body shared by ``model`` and ``extend``.
MODEL_BODY = 'model'

_DECLARATION_ERROR = 'declarations cannot be compiled as expressions'
_MODULE_ERROR = 'model declarations need the ORM compiler, which is not implemented yet'


# ---------------------------------------------------------------------------
# AST
# ---------------------------------------------------------------------------

@dataclass(slots=True)
class Field(Node):
    """``(field name: type [default] :key value...)``"""
    name: str
    type: TypeExpression
    default: Optional[Node] = None
    kwargs: tuple[NamedArgument, ...] = ()
    decorators: tuple[Decorator, ...] = ()

    def option(self, key: str) -> Optional[Node]:
        """The value of the named argument ``:key``, or None."""
        return next((kw.value for kw in self.kwargs if kw.name == key), None)


class _ModelBody:
    """Member accessors shared by model definitions and extensions."""
    __slots__ = ()

    @property
    def fields(self) -> tuple[Field, ...]:
        return tuple(m for m in self.members if isinstance(m, Field))

    @property
    def properties(self) -> tuple[Property, ...]:
        return tuple(m for m in self.members if isinstance(m, Property))

    @property
    def methods(self) -> tuple[Function, ...]:
        return tuple(m for m in self.members if isinstance(m, Function))

    @property
    def attributes(self) -> tuple[Let, ...]:
        """Model-level ``let`` bindings, such as ``(let title "...")``."""
        return tuple(m for m in self.members if isinstance(m, Let))

    def member(self, name: str) -> Optional[Node]:
        """The member declared as ``name``, or None."""
        return next((m for m in self.members if getattr(m, 'name', None) == name), None)


@dataclass(slots=True)
class ModelDefinition(_ModelBody, Node):
    """``(model name member...)``: ``name`` is the model's canonical identity."""
    name: str
    members: tuple[Node, ...]
    compile_error = _DECLARATION_ERROR
    module_compile_error = _MODULE_ERROR


@dataclass(slots=True)
class ModelExtension(_ModelBody, Node):
    """``(extend #name member...)``"""
    reference: Reference
    members: tuple[Node, ...]
    compile_error = _DECLARATION_ERROR
    module_compile_error = _MODULE_ERROR


@dataclass(slots=True)
class QuerySource(Node):
    reference: Reference
    alias: Optional[str] = None


@dataclass(slots=True)
class JoinClause(Node):
    source: QuerySource
    on: Node


@dataclass(slots=True)
class Ordering(Node):
    expression: Node
    direction: Optional[str] = None  # 'asc' | 'desc'


@dataclass(slots=True)
class Query(Node):
    source: QuerySource
    joins: tuple[JoinClause, ...]
    select: tuple[Node, ...]
    where: Optional[Node] = None
    group_by: tuple[Node, ...] = ()
    having: Optional[Node] = None
    order_by: tuple[Ordering, ...] = ()
    limit: Optional[Node] = None
    offset: Optional[Node] = None
    compile_error = "'join' queries must be compiled by the ORM query compiler"


# ---------------------------------------------------------------------------
# Extension
# ---------------------------------------------------------------------------

extension = Extension('orun.orbital.models', requires=[CORE])
extension.body(MODEL_BODY, extends=['type'])


def _model_members(p: Parser, nodes, owner: str) -> tuple[Node, ...]:
    """Parse a model body, rejecting two members with the same name."""
    members = p.parse_members(nodes, MODEL_BODY)
    seen: dict[str, Node] = {}
    for member in members:
        name = getattr(member, 'name', None)
        if name is None:
            continue
        if name in seen:
            raise OrbitalSyntaxError(f"duplicate member '{name}' in {owner}", member.span)
        seen[name] = member
    return tuple(members)


@extension.form('model', kind=FormKind.DECLARATION)
def model(p: Parser, form: SList, ctx: Context, decorators) -> ModelDefinition:
    """``"(" "model" identifier { model-member } ")"``"""
    name_node = form.items[1] if len(form.items) > 1 else None
    if name_node is not None and is_kind(name_node, TokenKind.REFERENCE):
        raise OrbitalSyntaxError(f"'model' declares a new model: write (model {name_node.value} ...); "
                                 f"use (extend #{name_node.value} ...) to extend an existing one", name_node.span)
    name = p.expect_identifier(name_node, form, 'model name')
    return ModelDefinition(name, _model_members(p, form.items[2:], f"model '{name}'"), span=form.span)


@extension.form('extend', kind=FormKind.DECLARATION)
def extend(p: Parser, form: SList, ctx: Context, decorators) -> ModelExtension:
    """``"(" "extend" reference { model-member } ")"``"""
    if len(form.items) < 2 or not is_kind(form.items[1], TokenKind.REFERENCE):
        found = form.items[1].describe() if len(form.items) > 1 else 'nothing'
        raise OrbitalSyntaxError(f"'extend' requires a model reference such as #res-partner, found {found}",
                                 form.span)
    ref = Reference(form.items[1].value, span=form.items[1].span)
    members = _model_members(p, form.items[2:], f"extension of '#{ref.name}'")
    return ModelExtension(ref, members, span=form.span)


@extension.form('field', kind=FormKind.MEMBER, decoratable=True, bodies=[MODEL_BODY])
def field(p: Parser, form: SList, ctx: Context, decorators) -> Field:
    """``"(" "field" identifier ":" type-expression [ expression ] { named-argument } ")"``"""
    name, ftype = p.parse_typed_header(form, 'field')
    positional, named = split_named(form.items[4:])
    if len(positional) > 1:
        raise OrbitalSyntaxError(f"field '{name}' accepts a single default expression; "
                                 f"use named arguments for metadata", positional[1].span)
    default = p.parse_expression(positional[0], ctx) if positional else None
    kwargs = p.parse_named_arguments(named, ctx, form)
    return Field(name, ftype, default, kwargs, decorators, span=form.span)


# ---------------------------------------------------------------------------
# Query (section 16)
# ---------------------------------------------------------------------------

#: Query clause keywords, in their required order.
QUERY_CLAUSES = ('select', 'where', 'group-by', 'having', 'order-by', 'limit', 'offset')


def _query_source(p: Parser, node: Optional[SExpr], owner: SList) -> QuerySource:
    """``reference | "(" "as" reference identifier ")"``"""
    if node is None:
        raise OrbitalSyntaxError("'join' requires a source model", owner.span)
    if is_kind(node, TokenKind.REFERENCE):
        return QuerySource(Reference(node.value, span=node.span), span=node.span)
    if (isinstance(node, SList) and len(node.items) == 3 and is_symbol(node.items[0], 'as')
            and is_kind(node.items[1], TokenKind.REFERENCE)):
        ref = Reference(node.items[1].value, span=node.items[1].span)
        return QuerySource(ref, p.expect_identifier(node.items[2], node, 'alias'), span=node.span)
    raise OrbitalSyntaxError('expected a query source: #model or (as #model alias)', node.span)


@extension.form('join')
def join(p: Parser, form: SList, ctx: Context, decorators) -> Query:
    """
    ``"(" "join" query-source { join-clause } "select" expression+ [ "where" expression ]
    [ "group-by" expression+ ] [ "having" expression ] [ "order-by" ordering+ ]
    [ "limit" expression ] [ "offset" expression ] ")"``
    """
    items = form.items
    source = _query_source(p, items[1] if len(items) > 1 else None, form)
    i = 2
    joins: list[JoinClause] = []
    while i < len(items) and head_text(items[i]) == 'join':
        clause = items[i]
        if len(clause.items) != 4 or not is_symbol(clause.items[2], 'on'):
            raise OrbitalSyntaxError('malformed join clause; expected (join source on condition)', clause.span)
        joins.append(JoinClause(_query_source(p, clause.items[1], clause),
                                p.parse_expression(clause.items[3], ctx), span=clause.span))
        i += 1
    if i >= len(items) or not is_symbol(items[i], 'select'):
        raise OrbitalSyntaxError("query requires a 'select' clause after its sources", form.span)

    # Split the rest into clauses: each runs until the next clause keyword at this level.
    clauses: dict[str, tuple[Atom, list[SExpr]]] = {}
    last_index = -1
    current: list[SExpr] = []
    for node in items[i:]:
        if is_symbol(node) and node.text in QUERY_CLAUSES:
            index = QUERY_CLAUSES.index(node.text)
            if node.text in clauses:
                raise OrbitalSyntaxError(f"duplicate '{node.text}' clause", node.span)
            if index < last_index:
                raise OrbitalSyntaxError(f"'{node.text}' clause is out of order; expected order: "
                                         f"{' '.join(QUERY_CLAUSES)}", node.span)
            last_index = index
            current = []
            clauses[node.text] = (node, current)
        else:
            current.append(node)

    def many(name: str) -> tuple[Node, ...]:
        if name not in clauses:
            return ()
        keyword, nodes = clauses[name]
        if not nodes:
            raise OrbitalSyntaxError(f"'{name}' clause requires at least one expression", keyword.span)
        return tuple(p.parse_expression(n, ctx) for n in nodes)

    def one(name: str) -> Optional[Node]:
        if name not in clauses:
            return None
        keyword, nodes = clauses[name]
        if len(nodes) != 1:
            raise OrbitalSyntaxError(f"'{name}' clause requires exactly one expression", keyword.span)
        return p.parse_expression(nodes[0], ctx)

    orderings: list[Ordering] = []
    if 'order-by' in clauses:
        keyword, nodes = clauses['order-by']
        j = 0
        while j < len(nodes):
            node = nodes[j]
            if is_symbol(node) and node.text in ('asc', 'desc'):
                raise OrbitalSyntaxError(f"'{node.text}' must follow an ordering expression", node.span)
            expr = p.parse_expression(node, ctx)
            direction = None
            if j + 1 < len(nodes) and is_symbol(nodes[j + 1]) and nodes[j + 1].text in ('asc', 'desc'):
                direction = nodes[j + 1].text
                j += 1
            orderings.append(Ordering(expr, direction, span=node.span.merge(nodes[j].span)))
            j += 1
        if not orderings:
            raise OrbitalSyntaxError("'order-by' clause requires at least one ordering", keyword.span)

    return Query(source, tuple(joins), many('select'), one('where'), many('group-by'), one('having'),
                 tuple(orderings), one('limit'), one('offset'), span=form.span)
