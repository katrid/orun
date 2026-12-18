"""
Orbital parser.

Implements the grammar described in ``docs/orbital/grammar.md`` in the three
stages the specification separates:

1. :func:`tokenize` -- the lexical grammar (section 3).
2. :func:`read` -- the generic reader (section 4). It produces balanced
   S-expressions (:class:`SList` / :class:`Atom`) with source spans and knows
   nothing about the meaning of any form.
3. :func:`parse` -- the semantic grammar of the recognized forms. Forms and
   declaration bodies are dispatched through a :class:`FormRegistry` and
   added by installing an :class:`Extension` (``docs/orbital/extensions.md``).
   The core language (sections 5-14) is the ``core`` extension; the Orbe ORM
   forms ``model``, ``extend``, ``field`` and ``join`` (sections 15-16) are the
   ``orbe`` extension. Registering a head or body that already exists is an
   error: an extension may not silently override a core form.

The parser checks structure only (form shapes, parameter rules, property
accessors, ``return``/``await`` placement, duplicate parameter and keyword
names). Symbol resolution, types, registered schemas and authorization belong
to the compiler (section 17).
"""
from __future__ import annotations

import ast
import importlib
import json
import keyword
import re
from dataclasses import dataclass, field
from typing import Callable, Iterable, Optional, Sequence, Union

__all__ = [
    # errors / spans
    'OrbitalSyntaxError', 'Position', 'Span',
    # lexer
    'Token', 'TokenKind', 'tokenize',
    # reader
    'Atom', 'SList', 'SExpr', 'read',
    # semantic AST
    'Node', 'Program', 'Literal', 'Path', 'Reference', 'Operator', 'NamedArgument',
    'Call', 'Let', 'Set', 'If', 'Return', 'Lambda', 'Await', 'While', 'IterationBinding',
    'For', 'Collect', 'TypeName', 'TypeRef', 'TypeApply', 'Parameter', 'Decorator',
    'Function', 'Accessor', 'Property', 'TypeDefinition', 'Field', 'ModelDefinition',
    'ModelExtension', 'QuerySource', 'JoinClause', 'Ordering', 'Query',
    # semantic parser
    'Context', 'FormKind', 'FormRegistry', 'Extension', 'CORE', 'Parser', 'load_extension',
    'core_extension', 'orbe_extension', 'DEFAULT_EXTENSIONS', 'core_registry', 'default_registry', 'parse',
    # python backend
    'OrbitalCompileError', 'compile_expression', 'python_name', 'BUILTIN_FUNCTIONS', 'RUNTIME_HELPERS',
    'builtin_python_name',
]


# ---------------------------------------------------------------------------
# Spans and errors
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class Position:
    offset: int
    line: int  # 1-based
    column: int  # 1-based


@dataclass(frozen=True, slots=True)
class Span:
    start: Position
    end: Position
    filename: str = '<orbital>'

    def merge(self, other: 'Span') -> 'Span':
        return Span(self.start, other.end, self.filename)

    def __str__(self):
        return f'{self.filename}:{self.start.line}:{self.start.column}'


class OrbitalSyntaxError(SyntaxError):
    """Raised for lexical, reader and form-structure errors."""

    def __init__(self, message: str, span: Optional[Span] = None):
        self.message = message
        self.span = span
        if span is not None:
            super().__init__(message, (span.filename, span.start.line, span.start.column, None))
        else:
            super().__init__(message)

    def __str__(self):
        if self.span is None:
            return self.message
        return f'{self.span}: {self.message}'


# ---------------------------------------------------------------------------
# Lexer (section 3)
# ---------------------------------------------------------------------------

class TokenKind:
    LPAREN = 'lparen'
    RPAREN = 'rparen'
    COLON = 'colon'
    SYMBOL = 'symbol'  # identifier or path: customer-name, self->total, Partner.get
    REFERENCE = 'reference'  # #res-partner
    DECORATOR = 'decorator'  # @event
    KEYWORD = 'keyword'  # :name
    OPERATOR = 'operator'
    STRING = 'string'
    INTEGER = 'integer'
    DECIMAL = 'decimal'
    BOOLEAN = 'boolean'
    NULL = 'null'

    LITERALS = frozenset({STRING, INTEGER, DECIMAL, BOOLEAN, NULL})


@dataclass(frozen=True, slots=True)
class Token:
    kind: str
    text: str
    value: object
    span: Span

    def describe(self) -> str:
        if self.kind in (TokenKind.LPAREN, TokenKind.RPAREN, TokenKind.COLON):
            return f"'{self.text}'"
        return f"{self.kind} '{self.text}'"


_IDENT = r'[A-Za-z_][A-Za-z0-9_]*(?:-[A-Za-z0-9_]+)*'
_IDENT_RE = re.compile(_IDENT)
_FULL_IDENT_RE = re.compile(_IDENT + r'\Z')
_PATH_RE = re.compile(_IDENT + r'(?:(?:\.|->)' + _IDENT + r')*')
_PATH_SPLIT_RE = re.compile(r'(\.|->)')
_NUMBER_RE = re.compile(r'-?[0-9]+(\.[0-9]+)?')
_STRING_RE = re.compile(r'"(?:[^"\\\x00-\x1f]|\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4}))*"')
# Longest operators first.
_OPERATORS = ('!=', '==', '<=', '>=', '=>', '|>', '+', '-', '*', '/', '%', '=', '<', '>')
_WHITESPACE = frozenset(' \t\r\n\f\v')
_DELIMITERS = _WHITESPACE | frozenset('();:')
_RESERVED_LITERALS = {'true': (TokenKind.BOOLEAN, True), 'false': (TokenKind.BOOLEAN, False),
                      'null': (TokenKind.NULL, None)}
_TEXT = object()  # emit(): use the token's source text as its value


class _Lexer:
    def __init__(self, source: str, filename: str):
        self.src = source
        self.filename = filename
        self.pos = 0
        self.line = 1
        self.col = 1

    def position(self) -> Position:
        return Position(self.pos, self.line, self.col)

    def advance(self, count: int):
        for ch in self.src[self.pos:self.pos + count]:
            if ch == '\n':
                self.line += 1
                self.col = 1
            else:
                self.col += 1
        self.pos += count

    def error(self, message: str, length: int = 1):
        start = self.position()
        end = Position(start.offset + length, start.line, start.column + length)
        raise OrbitalSyntaxError(message, Span(start, end, self.filename))

    def emit(self, kind: str, length: int, value=_TEXT) -> Token:
        start = self.position()
        text = self.src[self.pos:self.pos + length]
        self.advance(length)
        return Token(kind, text, text if value is _TEXT else value, Span(start, self.position(), self.filename))

    def check_delimited(self, token: Token):
        """Adjacent atoms must be separated by whitespace, a parenthesis or a colon."""
        if self.pos < len(self.src) and self.src[self.pos] not in _DELIMITERS:
            self.error(f'expected whitespace or delimiter after {token.describe()}, '
                       f'found {self.src[self.pos]!r}')

    def tokens(self) -> Iterable[Token]:
        src = self.src
        while self.pos < len(src):
            ch = src[self.pos]
            if ch in _WHITESPACE:
                self.advance(1)
                continue
            if ch == ';':
                end = src.find('\n', self.pos)
                self.advance((len(src) if end < 0 else end) - self.pos)
                continue
            if ch == '(':
                yield self.emit(TokenKind.LPAREN, 1)
                continue
            if ch == ')':
                yield self.emit(TokenKind.RPAREN, 1)
                continue
            if ch == ':':
                yield self.colon_or_keyword()
                continue
            if ch == '"':
                tok = self.string()
            elif ch == '#' or ch == '@':
                tok = self.prefixed(ch)
            elif ch.isascii() and (ch.isdigit() or (ch == '-' and src[self.pos + 1:self.pos + 2].isdigit())):
                tok = self.number()
            elif ch.isascii() and (ch.isalpha() or ch == '_'):
                tok = self.symbol()
            else:
                tok = self.operator()
            yield tok
            self.check_delimited(tok)

    def colon_or_keyword(self) -> Token:
        # ``:name`` is a keyword only when the colon starts a new token; a colon
        # attached to the preceding token (``a: int``, ``(): bool``) is punctuation.
        prev = self.src[self.pos - 1] if self.pos else ' '
        if prev in _WHITESPACE or prev == '(':
            m = _IDENT_RE.match(self.src, self.pos + 1)
            if m:
                tok = self.emit(TokenKind.KEYWORD, 1 + len(m.group()), m.group())
                self.check_delimited(tok)
                return tok
        return self.emit(TokenKind.COLON, 1)

    def string(self) -> Token:
        m = _STRING_RE.match(self.src, self.pos)
        if not m:
            end = self.src.find('\n', self.pos)
            rest = self.src[self.pos:len(self.src) if end < 0 else end]
            if rest.count('"') < 2:
                self.error('unterminated string literal', len(rest))
            self.error('invalid string literal: strings use JSON escaping', len(rest))
        return self.emit(TokenKind.STRING, len(m.group()), json.loads(m.group()))

    def prefixed(self, prefix: str) -> Token:
        kind = TokenKind.REFERENCE if prefix == '#' else TokenKind.DECORATOR
        m = _IDENT_RE.match(self.src, self.pos + 1)
        if not m:
            self.error(f"'{prefix}' must be immediately followed by an identifier")
        end = m.end()
        if self.src.startswith(('.', '->'), end) and kind == TokenKind.REFERENCE:
            self.error('model references are simple names; dotted or qualified references are not supported',
                       end - self.pos)
        return self.emit(kind, end - self.pos, m.group())

    def number(self) -> Token:
        m = _NUMBER_RE.match(self.src, self.pos)
        kind = TokenKind.DECIMAL if m.group(1) else TokenKind.INTEGER
        # Numbers retain their textual representation until typed.
        return self.emit(kind, len(m.group()))

    def symbol(self) -> Token:
        m = _PATH_RE.match(self.src, self.pos)
        text = m.group()
        if text in _RESERVED_LITERALS:
            kind, value = _RESERVED_LITERALS[text]
            return self.emit(kind, len(text), value)
        return self.emit(TokenKind.SYMBOL, len(text))

    def operator(self) -> Token:
        for op in _OPERATORS:
            if self.src.startswith(op, self.pos):
                return self.emit(TokenKind.OPERATOR, len(op))
        self.error(f'unexpected character {self.src[self.pos]!r}')


def tokenize(source: str, filename: str = '<orbital>') -> list[Token]:
    """Split Orbital source into tokens. Comments and whitespace are dropped."""
    return list(_Lexer(source, filename).tokens())


# ---------------------------------------------------------------------------
# Generic reader (section 4)
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class Atom:
    token: Token

    @property
    def kind(self) -> str:
        return self.token.kind

    @property
    def text(self) -> str:
        return self.token.text

    @property
    def value(self):
        return self.token.value

    @property
    def span(self) -> Span:
        return self.token.span

    def describe(self) -> str:
        return self.token.describe()


@dataclass(frozen=True, slots=True)
class SList:
    items: tuple['SExpr', ...]
    span: Span

    def describe(self) -> str:
        return 'empty list' if not self.items else 'list'

    def __len__(self):
        return len(self.items)


SExpr = Union[Atom, SList]


def read(source: str, filename: str = '<orbital>') -> list[SExpr]:
    """Read balanced S-expressions. Accepts any list, including empty ones."""
    top: list[SExpr] = []
    stack: list[tuple[Token, list[SExpr]]] = []
    for tok in _Lexer(source, filename).tokens():
        if tok.kind == TokenKind.LPAREN:
            stack.append((tok, []))
        elif tok.kind == TokenKind.RPAREN:
            if not stack:
                raise OrbitalSyntaxError("unexpected ')'", tok.span)
            open_tok, items = stack.pop()
            node = SList(tuple(items), open_tok.span.merge(tok.span))
            (stack[-1][1] if stack else top).append(node)
        else:
            (stack[-1][1] if stack else top).append(Atom(tok))
    if stack:
        raise OrbitalSyntaxError("unclosed '('", stack[-1][0].span)
    return top


# ---------------------------------------------------------------------------
# Semantic AST
# ---------------------------------------------------------------------------

@dataclass(slots=True, kw_only=True)
class Node:
    span: Optional[Span] = field(default=None, repr=False, compare=False)


@dataclass(slots=True)
class Literal(Node):
    kind: str  # string | integer | decimal | boolean | null
    value: object  # decoded str, bool, None, or the number's source text
    text: str


@dataclass(slots=True)
class Path(Node):
    """A symbol, possibly qualified: ``total``, ``self->customer->name``, ``Partner.get``."""
    text: str
    names: tuple[str, ...]
    separators: tuple[str, ...]  # '.' or '->', one fewer than names

    @property
    def is_simple(self) -> bool:
        return not self.separators


@dataclass(slots=True)
class Reference(Node):
    name: str  # ``#res-partner`` -> 'res-partner'


@dataclass(slots=True)
class Operator(Node):
    symbol: str


@dataclass(slots=True)
class NamedArgument(Node):
    name: str
    value: 'Expression'


@dataclass(slots=True)
class Call(Node):
    head: Union[Path, Operator]
    args: tuple['Expression', ...]
    kwargs: tuple[NamedArgument, ...] = ()


@dataclass(slots=True)
class Let(Node):
    name: str
    type: Optional['TypeExpression']
    value: 'Expression'


@dataclass(slots=True)
class Set(Node):
    target: Path
    value: 'Expression'


@dataclass(slots=True)
class If(Node):
    test: 'Expression'
    then: 'Expression'
    orelse: Optional['Expression'] = None


@dataclass(slots=True)
class Return(Node):
    value: Optional['Expression'] = None


@dataclass(slots=True)
class Parameter(Node):
    name: str
    type: 'TypeExpression'
    default: Optional['Expression'] = None


@dataclass(slots=True)
class Lambda(Node):
    params: Optional[tuple[Parameter, ...]]  # None when the parameter list is omitted
    body: tuple['Expression', ...]


@dataclass(slots=True)
class Await(Node):
    value: 'Expression'


@dataclass(slots=True)
class While(Node):
    test: 'Expression'
    body: tuple['Expression', ...]


@dataclass(slots=True)
class IterationBinding(Node):
    name: str
    iterable: 'Expression'


@dataclass(slots=True)
class For(Node):
    bindings: tuple[IterationBinding, ...]
    body: tuple['Expression', ...]


@dataclass(slots=True)
class Collect(Node):
    bindings: tuple[IterationBinding, ...]
    when: Optional['Expression']
    result: 'Expression'


@dataclass(slots=True)
class TypeName(Node):
    name: str


@dataclass(slots=True)
class TypeRef(Node):
    reference: Reference


@dataclass(slots=True)
class TypeApply(Node):
    """Parameterized type: ``(list #sale-order)``, ``(decimal 15 2)``."""
    name: str
    args: tuple[Union['TypeExpression', Literal], ...]


TypeExpression = Union[TypeName, TypeRef, TypeApply]


@dataclass(slots=True)
class Decorator(Node):
    name: str
    args: tuple['Expression', ...] = ()
    kwargs: tuple[NamedArgument, ...] = ()


@dataclass(slots=True)
class Function(Node):
    name: str
    params: tuple[Parameter, ...]
    returns: Optional[TypeExpression]
    body: tuple['Expression', ...]
    is_static: bool = False
    is_async: bool = False
    decorators: tuple[Decorator, ...] = ()


@dataclass(slots=True)
class Accessor(Node):
    kind: str  # 'get' | 'set'
    function: Lambda


@dataclass(slots=True)
class Property(Node):
    name: str
    type: TypeExpression
    initializer: Optional['Expression'] = None
    getter: Optional[Accessor] = None
    setter: Optional[Accessor] = None
    kwargs: tuple[NamedArgument, ...] = ()
    decorators: tuple[Decorator, ...] = ()


@dataclass(slots=True)
class TypeDefinition(Node):
    name: str
    members: tuple[Node, ...]
    decorators: tuple[Decorator, ...] = ()


@dataclass(slots=True)
class Field(Node):
    name: str
    type: TypeExpression
    default: Optional['Expression'] = None
    kwargs: tuple[NamedArgument, ...] = ()
    decorators: tuple[Decorator, ...] = ()


@dataclass(slots=True)
class ModelDefinition(Node):
    name: str
    members: tuple[Node, ...]


@dataclass(slots=True)
class ModelExtension(Node):
    reference: Reference
    members: tuple[Node, ...]


@dataclass(slots=True)
class QuerySource(Node):
    reference: Reference
    alias: Optional[str] = None


@dataclass(slots=True)
class JoinClause(Node):
    source: QuerySource
    on: 'Expression'


@dataclass(slots=True)
class Ordering(Node):
    expression: 'Expression'
    direction: Optional[str] = None  # 'asc' | 'desc'


@dataclass(slots=True)
class Query(Node):
    source: QuerySource
    joins: tuple[JoinClause, ...]
    select: tuple['Expression', ...]
    where: Optional['Expression'] = None
    group_by: tuple['Expression', ...] = ()
    having: Optional['Expression'] = None
    order_by: tuple[Ordering, ...] = ()
    limit: Optional['Expression'] = None
    offset: Optional['Expression'] = None


@dataclass(slots=True)
class Program(Node):
    body: tuple[Node, ...]


Expression = Node  # any expression node (Literal, Path, Call, Let, ...)


# ---------------------------------------------------------------------------
# Form registry
# ---------------------------------------------------------------------------

class FormKind:
    EXPRESSION = 'expression'  # valid wherever an expression is (and in bodies that allow it)
    DECLARATION = 'declaration'  # valid at program level (and in bodies that allow it)
    MEMBER = 'member'  # valid only inside the bodies that allow it


@dataclass(frozen=True, slots=True)
class Context:
    """Where a form is being parsed."""
    in_function: bool = False  # ``return`` is allowed
    is_async: bool = False  # ``await`` is allowed


FormHandler = Callable[['Parser', SList, Context, tuple[Decorator, ...]], Node]

#: Name of the extension that provides the core language forms.
CORE = 'core'


@dataclass(frozen=True, slots=True)
class _FormEntry:
    head: str
    handler: FormHandler
    kind: str
    decoratable: bool
    owner: str  # name of the extension that registered the form

    @property
    def core(self) -> bool:
        return self.owner == CORE


@dataclass(slots=True)
class _Body:
    """A declaration body (``type``, ``model``, ...) and the member forms it allows."""
    name: str
    extends: tuple[str, ...]  # bodies whose members are also allowed here
    heads: set[str]
    owner: str


def _describe_owner(owner: str) -> str:
    return 'the core language' if owner == CORE else f'extension {owner!r}'


class FormRegistry:
    """
    Maps a form head (a simple symbol or an operator) to its semantic handler,
    and declaration bodies (``type``, ``model``, ...) to the member forms they allow.

    A handler receives ``(parser, form, context, decorators)`` and returns a node.
    Forms and bodies are added by installing an :class:`Extension`. Nothing can
    be registered twice: an extension cannot override a core form or another
    extension's form.
    """

    def __init__(self):
        self._entries: dict[str, _FormEntry] = {}
        self._bodies: dict[str, _Body] = {}
        self._extensions: dict[str, 'Extension'] = {}

    # -- forms ----------------------------------------------------------------

    def register(self, head: str, handler: FormHandler, *, kind: str = FormKind.EXPRESSION,
                 decoratable: bool = False, bodies: Iterable[str] = (), owner: str = '<unnamed>'):
        """Register one form. Prefer :meth:`install` with an :class:`Extension`."""
        if kind not in (FormKind.EXPRESSION, FormKind.DECLARATION, FormKind.MEMBER):
            raise ValueError(f'unknown form kind {kind!r}')
        existing = self._entries.get(head)
        if existing is not None:
            origin = 'core form' if existing.core else 'form'
            raise ValueError(f'{origin} {head!r} is already registered by {_describe_owner(existing.owner)} '
                             f'and cannot be overridden')
        bodies = tuple(bodies)
        for body in bodies:
            self._body(body)
        self._entries[head] = _FormEntry(head, handler, kind, decoratable, owner)
        for body in bodies:
            self._bodies[body].heads.add(head)

    def get(self, head: str) -> Optional[_FormEntry]:
        return self._entries.get(head)

    def __contains__(self, head: str) -> bool:
        return head in self._entries

    # -- bodies ---------------------------------------------------------------

    def define_body(self, name: str, *, extends: Iterable[str] = (), owner: str = '<unnamed>'):
        """
        Define a declaration body. Members allowed in each body listed in
        ``extends`` are allowed here too, including ones added later.
        """
        if name in self._bodies:
            raise ValueError(f'body {name!r} is already defined by {_describe_owner(self._bodies[name].owner)}')
        extends = tuple(extends)
        for parent in extends:
            self._body(parent)
        self._bodies[name] = _Body(name, extends, set(), owner)

    def allow(self, body: str, *heads: str):
        """Allow already registered forms as members of ``body``."""
        target = self._body(body)
        for head in heads:
            if head not in self._entries:
                raise ValueError(f'cannot allow unknown form {head!r} in body {body!r}')
        target.heads.update(heads)

    def members(self, body: str) -> frozenset[str]:
        """Heads allowed in ``body``, including those inherited through ``extends``."""
        found = self._body(body)
        heads = set(found.heads)
        for parent in found.extends:
            heads |= self.members(parent)
        return frozenset(heads)

    def bodies_of(self, head: str) -> list[str]:
        """Bodies in which ``head`` is allowed, in definition order."""
        return [name for name in self._bodies if head in self.members(name)]

    def has_body(self, name: str) -> bool:
        return name in self._bodies

    def _body(self, name: str) -> _Body:
        try:
            return self._bodies[name]
        except KeyError:
            raise ValueError(f'unknown body {name!r}') from None

    # -- extensions -----------------------------------------------------------

    def install(self, extension: Union['Extension', str]) -> 'FormRegistry':
        """
        Install an :class:`Extension`, or the extension of the module at a
        dotted path (``'orun.orbital.models'``). Its requirements are installed
        first. Installation is all-or-nothing: on a conflict the registry is
        left unchanged. Installing the same extension again does nothing.
        """
        if isinstance(extension, str):
            extension = load_extension(extension)
        installed = self._extensions.get(extension.name)
        if installed is extension:
            return self
        if installed is not None:
            raise ValueError(f'a different extension named {extension.name!r} is already installed')
        staged = self.copy()
        for requirement in extension.requires:
            if requirement not in staged._extensions:
                try:
                    required = load_extension(requirement)
                except ModuleNotFoundError as e:
                    if e.name is None or not requirement.startswith(e.name):
                        raise
                    raise ValueError(f'extension {extension.name!r} requires {requirement!r}, '
                                     f'which is not installed and cannot be imported') from None
                staged.install(required)
        extension.apply(staged)
        staged._extensions[extension.name] = extension
        self._entries, self._bodies, self._extensions = staged._entries, staged._bodies, staged._extensions
        return self

    @property
    def extensions(self) -> tuple[str, ...]:
        """Names of the installed extensions, in installation order."""
        return tuple(self._extensions)

    def copy(self) -> 'FormRegistry':
        new = FormRegistry()
        new._entries = dict(self._entries)
        new._bodies = {name: _Body(b.name, b.extends, set(b.heads), b.owner) for name, b in self._bodies.items()}
        new._extensions = dict(self._extensions)
        return new


class Extension:
    """
    A named set of Orbital forms and bodies, installed into a
    :class:`FormRegistry` as one unit.

    An extension module defines a module-level ``extension``::

        from orun.orbital.parser import Extension, FormKind

        extension = Extension('acme.menus', requires=['orun.orbital.models'])
        extension.body('menu')

        @extension.form('menu', kind=FormKind.DECLARATION)
        def menu(parser, form, ctx, decorators):
            ...
            members = parser.parse_members(form.items[2:], 'menu')

        @extension.form('item', kind=FormKind.MEMBER, bodies=['menu'])
        def item(parser, form, ctx, decorators):
            ...

    Steps are applied in declaration order, so define a body before forms
    that are members of it. ``requires`` lists extensions (by name, which for
    importable extensions is their module path) that must be installed first.
    """

    def __init__(self, name: str, *, requires: Iterable[str] = ()):
        self.name = name
        self.requires = tuple(requires)
        self._steps: list[tuple] = []

    def body(self, name: str, *, extends: Iterable[str] = ()) -> str:
        """Declare a body whose members are parsed with :meth:`Parser.parse_members`."""
        self._steps.append(('body', name, tuple(extends)))
        return name

    def allow(self, body: str, *heads: str):
        """Allow existing forms (core or from a required extension) in ``body``."""
        self._steps.append(('allow', body, heads))

    def form(self, head: str, *, kind: str = FormKind.EXPRESSION, decoratable: bool = False,
             bodies: Iterable[str] = ()):
        """Decorator registering ``handler`` for the form ``(head ...)``."""
        def decorator(handler: FormHandler) -> FormHandler:
            self._steps.append(('form', head, handler, kind, decoratable, tuple(bodies)))
            return handler
        return decorator

    @property
    def heads(self) -> tuple[str, ...]:
        """Form heads this extension registers."""
        return tuple(step[1] for step in self._steps if step[0] == 'form')

    def apply(self, registry: FormRegistry):
        """Add this extension's bodies and forms to ``registry`` (use :meth:`FormRegistry.install`)."""
        for step in self._steps:
            if step[0] == 'body':
                registry.define_body(step[1], extends=step[2], owner=self.name)
            elif step[0] == 'allow':
                registry.allow(step[1], *step[2])
            else:
                _, head, handler, kind, decoratable, bodies = step
                registry.register(head, handler, kind=kind, decoratable=decoratable, bodies=bodies,
                                  owner=self.name)

    def __repr__(self):
        return f'<Extension {self.name!r}>'


def load_extension(path: str) -> Extension:
    """Import the module at ``path`` and return its module-level ``extension``."""
    module = importlib.import_module(path)
    extension = getattr(module, 'extension', None)
    if not isinstance(extension, Extension):
        raise TypeError(f"module {path!r} does not define an Orbital extension "
                        f"(expected a module-level 'extension' of type Extension)")
    return extension


# ---------------------------------------------------------------------------
# Semantic parser
# ---------------------------------------------------------------------------

def _is_symbol(node: SExpr, text: Optional[str] = None) -> bool:
    return isinstance(node, Atom) and node.kind == TokenKind.SYMBOL and (text is None or node.text == text)


def _is_kind(node: SExpr, kind: str) -> bool:
    return isinstance(node, Atom) and node.kind == kind


def _head_text(node: SExpr) -> Optional[str]:
    """The text of a list's head when it is a simple symbol or an operator."""
    if isinstance(node, SList) and node.items:
        head = node.items[0]
        if _is_kind(head, TokenKind.OPERATOR) or (_is_symbol(head) and _FULL_IDENT_RE.match(head.text)):
            return head.text
    return None


def _is_decorator_form(node: SExpr) -> bool:
    return isinstance(node, SList) and bool(node.items) and _is_kind(node.items[0], TokenKind.DECORATOR)


class Parser:
    """Turns reader output into the semantic AST using a :class:`FormRegistry`."""

    def __init__(self, registry: Optional[FormRegistry] = None):
        self.registry = registry if registry is not None else default_registry()

    # -- entry points -------------------------------------------------------

    def parse(self, source: str, filename: str = '<orbital>') -> Program:
        nodes = read(source, filename)
        body = self.parse_sequence(nodes, Context(), body=None)
        span = nodes[0].span.merge(nodes[-1].span) if nodes else None
        return Program(tuple(body), span=span)

    def parse_members(self, nodes: Sequence[SExpr], body: str) -> list[Node]:
        """Parse the members of a declaration body registered as ``body`` (for form handlers)."""
        return self.parse_sequence(nodes, Context(), body=body)

    def parse_sequence(self, nodes: Sequence[SExpr], ctx: Context, body: Optional[str] = None) -> list[Node]:
        """
        Parse a program (``body is None``) or the members of a declaration body,
        attaching decorators to the declaration that follows them.
        """
        result: list[Node] = []
        decorators: list[Decorator] = []
        for node in nodes:
            if _is_decorator_form(node):
                decorators.append(self.parse_decorator(node, ctx))
                continue
            result.append(self.parse_item(node, ctx, body, tuple(decorators)))
            decorators = []
        if decorators:
            raise OrbitalSyntaxError('decorator is not followed by a declaration', decorators[-1].span)
        return result

    def member_only_error(self, head: str, node: SExpr, suffix: str = '') -> OrbitalSyntaxError:
        bodies = self.registry.bodies_of(head)
        where = f"a {' or '.join(bodies)} body" if bodies else 'a declaration body'
        return OrbitalSyntaxError(f"'{head}' is only valid inside {where}{suffix}", node.span)

    def parse_item(self, node: SExpr, ctx: Context, body: Optional[str],
                   decorators: tuple[Decorator, ...]) -> Node:
        head = _head_text(node)
        entry = self.registry.get(head) if head is not None else None
        if body is not None:
            allowed = self.registry.members(body)
            if head not in allowed or entry is None:
                what = f"'{head}'" if head else node.describe()
                raise OrbitalSyntaxError(
                    f'{what} is not a valid member of a {body} body; expected one of: {", ".join(sorted(allowed))}',
                    node.span)
        elif entry is not None and entry.kind == FormKind.MEMBER:
            raise self.member_only_error(head, node)
        if decorators and (entry is None or not entry.decoratable):
            target = f"'{head}'" if head else node.describe()
            raise OrbitalSyntaxError(f'decorators cannot be applied to {target}', node.span)
        if entry is not None and entry.kind in (FormKind.DECLARATION, FormKind.MEMBER):
            return entry.handler(self, node, ctx, decorators)
        return self.parse_expression(node, ctx)

    # -- expressions ----------------------------------------------------------

    def parse_expression(self, node: SExpr, ctx: Context) -> Node:
        if isinstance(node, Atom):
            return self.parse_atom(node)
        if not node.items:
            raise OrbitalSyntaxError('an empty list is not an expression', node.span)
        if _is_decorator_form(node):
            raise OrbitalSyntaxError('decorators are only valid before a declaration', node.span)
        head = _head_text(node)
        entry = self.registry.get(head) if head is not None else None
        if entry is not None:
            if entry.kind == FormKind.MEMBER:
                raise self.member_only_error(head, node, ', not as an expression')
            if entry.kind != FormKind.EXPRESSION:
                raise OrbitalSyntaxError(f"'{head}' is only valid as a declaration, not as an expression", node.span)
            return entry.handler(self, node, ctx, ())
        return self.parse_call(node, ctx)

    def parse_atom(self, node: Atom) -> Node:
        kind = node.kind
        if kind in TokenKind.LITERALS:
            return Literal(kind, node.value, node.text, span=node.span)
        if kind == TokenKind.SYMBOL:
            return self.make_path(node)
        if kind == TokenKind.REFERENCE:
            return Reference(node.value, span=node.span)
        raise OrbitalSyntaxError(f'unexpected {node.describe()} in expression position', node.span)

    @staticmethod
    def make_path(node: Atom) -> Path:
        parts = _PATH_SPLIT_RE.split(node.text)
        return Path(node.text, tuple(parts[0::2]), tuple(parts[1::2]), span=node.span)

    def parse_call(self, node: SList, ctx: Context) -> Call:
        head_node = node.items[0]
        if _is_symbol(head_node):
            head = self.make_path(head_node)
        elif _is_kind(head_node, TokenKind.OPERATOR):
            head = Operator(head_node.text, span=head_node.span)
        else:
            raise OrbitalSyntaxError(f'a call head must be a path or operator, found {head_node.describe()}',
                                     head_node.span)
        args, kwargs = self.parse_arguments(node.items[1:], ctx, node)
        return Call(head, args, kwargs, span=node.span)

    def parse_arguments(self, items: Sequence[SExpr], ctx: Context,
                        owner: SList) -> tuple[tuple[Node, ...], tuple[NamedArgument, ...]]:
        """``{ expression }, { keyword, expression }``"""
        args: list[Node] = []
        i = 0
        while i < len(items) and not _is_kind(items[i], TokenKind.KEYWORD):
            args.append(self.parse_expression(items[i], ctx))
            i += 1
        return tuple(args), self.parse_named_arguments(items[i:], ctx, owner)

    def parse_named_arguments(self, items: Sequence[SExpr], ctx: Context,
                              owner: SList) -> tuple[NamedArgument, ...]:
        kwargs: list[NamedArgument] = []
        seen: set[str] = set()
        i = 0
        while i < len(items):
            key = items[i]
            if not _is_kind(key, TokenKind.KEYWORD):
                raise OrbitalSyntaxError(f'positional argument after named arguments: {key.describe()}', key.span)
            if i + 1 >= len(items):
                raise OrbitalSyntaxError(f"named argument ':{key.value}' has no value", key.span)
            if key.value in seen:
                raise OrbitalSyntaxError(f"duplicate named argument ':{key.value}'", key.span)
            seen.add(key.value)
            value = self.parse_expression(items[i + 1], ctx)
            kwargs.append(NamedArgument(key.value, value, span=key.span.merge(items[i + 1].span)))
            i += 2
        return tuple(kwargs)

    def parse_body(self, items: Sequence[SExpr], ctx: Context, owner: SList, what: str) -> tuple[Node, ...]:
        if not items:
            raise OrbitalSyntaxError(f'{what} requires at least one body expression', owner.span)
        return tuple(self.parse_expression(item, ctx) for item in items)

    # -- shared pieces --------------------------------------------------------

    @staticmethod
    def expect_identifier(node: Optional[SExpr], owner: SList, what: str) -> str:
        if node is None:
            raise OrbitalSyntaxError(f'missing {what}', owner.span)
        if _is_kind(node, TokenKind.BOOLEAN) or _is_kind(node, TokenKind.NULL):
            raise OrbitalSyntaxError(f"'{node.text}' is reserved and cannot be used as {what}", node.span)
        if not _is_symbol(node) or not _FULL_IDENT_RE.match(node.text):
            raise OrbitalSyntaxError(f'expected {what} (identifier), found {node.describe()}', node.span)
        return node.text

    def parse_type(self, node: Optional[SExpr], owner: SList) -> TypeExpression:
        """``identifier | reference | "(" identifier type-argument { type-argument } ")"``"""
        if node is None:
            raise OrbitalSyntaxError('missing type expression', owner.span)
        if isinstance(node, Atom):
            if node.kind == TokenKind.REFERENCE:
                return TypeRef(Reference(node.value, span=node.span), span=node.span)
            return TypeName(self.expect_identifier(node, owner, 'type name'), span=node.span)
        if len(node.items) < 2:
            raise OrbitalSyntaxError('a parameterized type requires a name and at least one argument', node.span)
        name = self.expect_identifier(node.items[0], node, 'type constructor')
        args: list[Union[TypeExpression, Literal]] = []
        for arg in node.items[1:]:
            if _is_kind(arg, TokenKind.INTEGER):
                args.append(Literal(arg.kind, arg.value, arg.text, span=arg.span))
            else:
                args.append(self.parse_type(arg, node))
        return TypeApply(name, tuple(args), span=node.span)

    def parse_parameters(self, node: SExpr, ctx: Context) -> tuple[Parameter, ...]:
        """``"(" { identifier ":" type-expression [ "=" expression ] } ")"``"""
        if not isinstance(node, SList):
            raise OrbitalSyntaxError(f'expected a parameter list, found {node.describe()}', node.span)
        params: list[Parameter] = []
        seen: set[str] = set()
        items = node.items
        i = 0
        while i < len(items):
            name_node = items[i]
            name = self.expect_identifier(name_node, node, 'parameter name')
            if i + 1 >= len(items) or not _is_kind(items[i + 1], TokenKind.COLON):
                raise OrbitalSyntaxError(f"parameter '{name}' requires a type annotation ('{name}: type')",
                                         name_node.span)
            ptype = self.parse_type(items[i + 2] if i + 2 < len(items) else None, node)
            i += 3
            default = None
            if i < len(items) and _is_kind(items[i], TokenKind.OPERATOR) and items[i].text == '=':
                if i + 1 >= len(items):
                    raise OrbitalSyntaxError(f"parameter '{name}' is missing its default value", items[i].span)
                default = self.parse_expression(items[i + 1], ctx)
                i += 2
            if name in seen:
                raise OrbitalSyntaxError(f"duplicate parameter '{name}'", name_node.span)
            seen.add(name)
            if default is None and params and params[-1].default is not None:
                raise OrbitalSyntaxError(f"required parameter '{name}' follows a parameter with a default",
                                         name_node.span)
            end = items[i - 1].span
            params.append(Parameter(name, ptype, default, span=name_node.span.merge(end)))
        return tuple(params)

    def parse_decorator(self, node: SList, ctx: Context) -> Decorator:
        """``"(" decorator-name { expression } { named-argument } ")"``"""
        args, kwargs = self.parse_arguments(node.items[1:], ctx, node)
        return Decorator(node.items[0].value, args, kwargs, span=node.span)

    def parse_iteration_bindings(self, items: Sequence[SExpr], ctx: Context,
                                 owner: SList) -> tuple[list[IterationBinding], int]:
        """Leading ``(name in expression)`` forms; returns bindings and the index after them."""
        bindings: list[IterationBinding] = []
        i = 0
        while i < len(items) and self.is_iteration_binding(items[i]):
            item = items[i]
            name = self.expect_identifier(item.items[0], item, 'iteration variable')
            bindings.append(IterationBinding(name, self.parse_expression(item.items[2], ctx), span=item.span))
            i += 1
        if not bindings:
            raise OrbitalSyntaxError("expected an iteration binding '(name in expression)'", owner.span)
        return bindings, i

    @staticmethod
    def is_iteration_binding(node: SExpr) -> bool:
        return isinstance(node, SList) and len(node.items) == 3 and _is_symbol(node.items[1], 'in')


# ---------------------------------------------------------------------------
# Core form handlers
# ---------------------------------------------------------------------------

def _arity(form: SList, minimum: int, maximum: Optional[int], usage: str):
    count = len(form.items) - 1
    if count < minimum or (maximum is not None and count > maximum):
        raise OrbitalSyntaxError(f'malformed {form.items[0].text!r}; expected {usage}', form.span)


def _let(p: Parser, form: SList, ctx: Context, _decorators) -> Let:
    """``"(" "let" identifier [ ":" type-expression ] expression ")"``"""
    items = form.items
    name = p.expect_identifier(items[1] if len(items) > 1 else None, form, 'variable name')
    i, vtype = 2, None
    if i < len(items) and _is_kind(items[i], TokenKind.COLON):
        vtype = p.parse_type(items[i + 1] if i + 1 < len(items) else None, form)
        i += 2
    if len(items) - i != 1:
        raise OrbitalSyntaxError("malformed 'let'; expected (let name [: type] expression)", form.span)
    return Let(name, vtype, p.parse_expression(items[i], ctx), span=form.span)


def _set(p: Parser, form: SList, ctx: Context, _decorators) -> Set:
    """``"(" "set" path expression ")"``"""
    _arity(form, 2, 2, '(set target expression)')
    target = form.items[1]
    if not _is_symbol(target):
        raise OrbitalSyntaxError(f"'set' target must be a path, found {target.describe()}", target.span)
    return Set(p.make_path(target), p.parse_expression(form.items[2], ctx), span=form.span)


def _if(p: Parser, form: SList, ctx: Context, _decorators) -> If:
    """``"(" "if" expression expression [ expression ] ")"``"""
    _arity(form, 2, 3, '(if condition then [else])')
    parts = [p.parse_expression(item, ctx) for item in form.items[1:]]
    return If(parts[0], parts[1], parts[2] if len(parts) > 2 else None, span=form.span)


def _return(p: Parser, form: SList, ctx: Context, _decorators) -> Return:
    """``"(" "return" [ expression ] ")"``"""
    _arity(form, 0, 1, '(return [expression])')
    if not ctx.in_function:
        raise OrbitalSyntaxError("'return' is only valid inside a function or lambda body", form.span)
    value = p.parse_expression(form.items[1], ctx) if len(form.items) > 1 else None
    return Return(value, span=form.span)


def _await(p: Parser, form: SList, ctx: Context, _decorators) -> Await:
    """``"(" "await" expression ")"``"""
    _arity(form, 1, 1, '(await expression)')
    if not ctx.is_async:
        raise OrbitalSyntaxError("'await' is only valid inside an async function", form.span)
    return Await(p.parse_expression(form.items[1], ctx), span=form.span)


def _lambda(p: Parser, form: SList, ctx: Context, _decorators) -> Lambda:
    """``"(" "=>" [ parameter-list ] expression { expression } ")"``"""
    items = form.items[1:]
    params = None
    # A leading list is a parameter list when it is empty or its second token is a colon.
    if items and isinstance(items[0], SList) and (
            not items[0].items or (len(items[0].items) > 1 and _is_kind(items[0].items[1], TokenKind.COLON))):
        params = p.parse_parameters(items[0], ctx)
        items = items[1:]
    # v0.1: lambda bodies are synchronous and do not inherit an async context.
    body = p.parse_body(items, Context(in_function=True, is_async=False), form, "'=>'")
    return Lambda(params, body, span=form.span)


def _while(p: Parser, form: SList, ctx: Context, _decorators) -> While:
    """``"(" "while" expression expression { expression } ")"``"""
    if len(form.items) < 2:
        raise OrbitalSyntaxError("malformed 'while'; expected (while condition body...)", form.span)
    test = p.parse_expression(form.items[1], ctx)
    return While(test, p.parse_body(form.items[2:], ctx, form, "'while'"), span=form.span)


def _for(p: Parser, form: SList, ctx: Context, _decorators) -> For:
    """``"(" "for" iteration-binding { iteration-binding } expression { expression } ")"``"""
    bindings, i = p.parse_iteration_bindings(form.items[1:], ctx, form)
    body = p.parse_body(form.items[1 + i:], ctx, form, "'for'")
    return For(tuple(bindings), body, span=form.span)


def _collect(p: Parser, form: SList, ctx: Context, _decorators) -> Collect:
    """``"(" "collect" iteration-binding { iteration-binding } [ "(" "when" expression ")" ] expression ")"``"""
    bindings, i = p.parse_iteration_bindings(form.items[1:], ctx, form)
    rest = form.items[1 + i:]
    when = None
    if len(rest) > 1 and isinstance(rest[0], SList) and rest[0].items and _is_symbol(rest[0].items[0], 'when'):
        clause = rest[0]
        if len(clause.items) != 2:
            raise OrbitalSyntaxError("malformed 'when' clause; expected (when condition)", clause.span)
        when = p.parse_expression(clause.items[1], ctx)
        rest = rest[1:]
    if len(rest) != 1:
        raise OrbitalSyntaxError("'collect' requires exactly one result expression", form.span)
    return Collect(tuple(bindings), when, p.parse_expression(rest[0], ctx), span=form.span)


def _function(p: Parser, form: SList, ctx: Context, decorators) -> Function:
    """``"(" [ "static" ] [ "async" ] "fn" identifier parameter-list [ ":" type-expression ] expression+ ")"``"""
    items = form.items
    i = 0
    is_static = is_async = False
    if _is_symbol(items[i], 'static'):
        is_static, i = True, i + 1
    if i < len(items) and _is_symbol(items[i], 'async'):
        is_async, i = True, i + 1
    if i < len(items) and _is_symbol(items[i], 'static'):
        raise OrbitalSyntaxError("modifier order is fixed: write 'static async fn', not 'async static fn'",
                                 items[i].span)
    if i >= len(items) or not _is_symbol(items[i], 'fn'):
        found = items[i].describe() if i < len(items) else 'end of form'
        raise OrbitalSyntaxError(f"expected 'fn' after function modifiers, found {found}", form.span)
    i += 1
    name = p.expect_identifier(items[i] if i < len(items) else None, form, 'function name')
    i += 1
    if i >= len(items):
        raise OrbitalSyntaxError(f"function '{name}' requires a parameter list, e.g. ()", form.span)
    params = p.parse_parameters(items[i], ctx)
    i += 1
    returns = None
    if i < len(items) and _is_kind(items[i], TokenKind.COLON):
        returns = p.parse_type(items[i + 1] if i + 1 < len(items) else None, form)
        i += 2
    body = p.parse_body(items[i:], Context(in_function=True, is_async=is_async), form, f"function '{name}'")
    return Function(name, params, returns, body, is_static, is_async, decorators, span=form.span)


def _type_definition(p: Parser, form: SList, ctx: Context, decorators) -> TypeDefinition:
    """``"(" "type" identifier { type-member } ")"``"""
    name = p.expect_identifier(form.items[1] if len(form.items) > 1 else None, form, 'type name')
    members = p.parse_members(form.items[2:], 'type')
    return TypeDefinition(name, tuple(members), decorators, span=form.span)


def _split_named(items: Sequence[SExpr]) -> tuple[Sequence[SExpr], Sequence[SExpr]]:
    for i, item in enumerate(items):
        if _is_kind(item, TokenKind.KEYWORD):
            return items[:i], items[i:]
    return items, ()


def _typed_member_header(p: Parser, form: SList, what: str) -> tuple[str, TypeExpression]:
    """``identifier ":" type-expression`` shared by ``property`` and ``field``."""
    items = form.items
    name = p.expect_identifier(items[1] if len(items) > 1 else None, form, f'{what} name')
    if len(items) < 3 or not _is_kind(items[2], TokenKind.COLON):
        raise OrbitalSyntaxError(f"{what} '{name}' requires a type annotation ('{name}: type')", form.span)
    return name, p.parse_type(items[3] if len(items) > 3 else None, form)


def _property(p: Parser, form: SList, ctx: Context, decorators) -> Property:
    """``"(" "property" identifier ":" type-expression [ initializer | accessor [ accessor ] ] { named } ")"``"""
    name, ptype = _typed_member_header(p, form, 'property')
    positional, named = _split_named(form.items[4:])
    kwargs = p.parse_named_arguments(named, ctx, form)
    initializer = None
    accessors: dict[str, Accessor] = {}
    if positional and _head_text(positional[0]) in ('get', 'set'):
        for node in positional:
            kind = _head_text(node)
            if kind not in ('get', 'set'):
                raise OrbitalSyntaxError(f"property '{name}' cannot have both an initializer and accessors",
                                         node.span)
            if kind in accessors:
                raise OrbitalSyntaxError(f"duplicate '{kind}' accessor for property '{name}'", node.span)
            if len(node.items) != 2 or _head_text(node.items[1]) != '=>':
                raise OrbitalSyntaxError(f"accessor '{kind}' must wrap a lambda: ({kind} (=> ...))", node.span)
            accessors[kind] = Accessor(kind, _lambda(p, node.items[1], ctx, ()), span=node.span)
    elif len(positional) == 1:
        initializer = p.parse_expression(positional[0], ctx)
    elif len(positional) > 1:
        raise OrbitalSyntaxError(f"property '{name}' accepts a single initializer expression", positional[1].span)
    return Property(name, ptype, initializer, accessors.get('get'), accessors.get('set'), kwargs, decorators,
                    span=form.span)


#: The core language (sections 5-14), installed like any other extension.
core_extension = Extension(CORE)
core_extension.body('type')
for _head, _handler in (('let', _let), ('set', _set), ('if', _if), ('return', _return),
                        ('await', _await), ('=>', _lambda), ('while', _while), ('for', _for),
                        ('collect', _collect)):
    core_extension.form(_head)(_handler)
core_extension.allow('type', 'let')
for _head in ('fn', 'static', 'async'):
    core_extension.form(_head, kind=FormKind.DECLARATION, decoratable=True, bodies=['type'])(_function)
core_extension.form('type', kind=FormKind.DECLARATION, decoratable=True)(_type_definition)
core_extension.form('property', kind=FormKind.MEMBER, decoratable=True, bodies=['type'])(_property)
del _head, _handler


def core_registry() -> FormRegistry:
    """Registry with only the core language forms (sections 5-14)."""
    return FormRegistry().install(core_extension)


# ---------------------------------------------------------------------------
# Orbe ORM forms (sections 15-16)
# ---------------------------------------------------------------------------

def _field(p: Parser, form: SList, ctx: Context, decorators) -> Field:
    """``"(" "field" identifier ":" type-expression [ expression ] { named-argument } ")"``"""
    name, ftype = _typed_member_header(p, form, 'field')
    positional, named = _split_named(form.items[4:])
    if len(positional) > 1:
        raise OrbitalSyntaxError(f"field '{name}' accepts a single default expression; "
                                 f"use named arguments for metadata", positional[1].span)
    default = p.parse_expression(positional[0], ctx) if positional else None
    kwargs = p.parse_named_arguments(named, ctx, form)
    return Field(name, ftype, default, kwargs, decorators, span=form.span)


def _model(p: Parser, form: SList, ctx: Context, _decorators) -> ModelDefinition:
    """``"(" "model" identifier { model-member } ")"``"""
    name = p.expect_identifier(form.items[1] if len(form.items) > 1 else None, form, 'model name')
    members = p.parse_members(form.items[2:], 'model')
    return ModelDefinition(name, tuple(members), span=form.span)


def _extend(p: Parser, form: SList, ctx: Context, _decorators) -> ModelExtension:
    """``"(" "extend" reference { model-member } ")"``"""
    if len(form.items) < 2 or not _is_kind(form.items[1], TokenKind.REFERENCE):
        found = form.items[1].describe() if len(form.items) > 1 else 'nothing'
        raise OrbitalSyntaxError(f"'extend' requires a model reference such as #res-partner, found {found}",
                                 form.span)
    ref = Reference(form.items[1].value, span=form.items[1].span)
    members = p.parse_members(form.items[2:], 'model')
    return ModelExtension(ref, tuple(members), span=form.span)


_QUERY_CLAUSES = ('select', 'where', 'group-by', 'having', 'order-by', 'limit', 'offset')


def _query_source(p: Parser, node: Optional[SExpr], owner: SList) -> QuerySource:
    """``reference | "(" "as" reference identifier ")"``"""
    if node is None:
        raise OrbitalSyntaxError("'join' requires a source model", owner.span)
    if _is_kind(node, TokenKind.REFERENCE):
        return QuerySource(Reference(node.value, span=node.span), span=node.span)
    if (isinstance(node, SList) and len(node.items) == 3 and _is_symbol(node.items[0], 'as')
            and _is_kind(node.items[1], TokenKind.REFERENCE)):
        ref = Reference(node.items[1].value, span=node.items[1].span)
        return QuerySource(ref, p.expect_identifier(node.items[2], node, 'alias'), span=node.span)
    raise OrbitalSyntaxError('expected a query source: #model or (as #model alias)', node.span)


def _query(p: Parser, form: SList, ctx: Context, _decorators) -> Query:
    """
    ``"(" "join" query-source { join-clause } "select" expression+ [ "where" expression ]
    [ "group-by" expression+ ] [ "having" expression ] [ "order-by" ordering+ ]
    [ "limit" expression ] [ "offset" expression ] ")"``
    """
    items = form.items
    source = _query_source(p, items[1] if len(items) > 1 else None, form)
    i = 2
    joins: list[JoinClause] = []
    while i < len(items) and _head_text(items[i]) == 'join':
        clause = items[i]
        if len(clause.items) != 4 or not _is_symbol(clause.items[2], 'on'):
            raise OrbitalSyntaxError('malformed join clause; expected (join source on condition)', clause.span)
        joins.append(JoinClause(_query_source(p, clause.items[1], clause),
                                p.parse_expression(clause.items[3], ctx), span=clause.span))
        i += 1
    if i >= len(items) or not _is_symbol(items[i], 'select'):
        raise OrbitalSyntaxError("query requires a 'select' clause after its sources", form.span)

    # Split the rest into clauses: each runs until the next clause keyword at this level.
    clauses: dict[str, tuple[Atom, list[SExpr]]] = {}
    last_index = -1
    current: Optional[list[SExpr]] = None
    for node in items[i:]:
        if _is_symbol(node) and node.text in _QUERY_CLAUSES:
            index = _QUERY_CLAUSES.index(node.text)
            if node.text in clauses:
                raise OrbitalSyntaxError(f"duplicate '{node.text}' clause", node.span)
            if index < last_index:
                raise OrbitalSyntaxError(f"'{node.text}' clause is out of order; expected order: "
                                         f"{' '.join(_QUERY_CLAUSES)}", node.span)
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
            if _is_symbol(node) and node.text in ('asc', 'desc'):
                raise OrbitalSyntaxError(f"'{node.text}' must follow an ordering expression", node.span)
            expr = p.parse_expression(node, ctx)
            direction = None
            if j + 1 < len(nodes) and _is_symbol(nodes[j + 1]) and nodes[j + 1].text in ('asc', 'desc'):
                direction = nodes[j + 1].text
                j += 1
            orderings.append(Ordering(expr, direction, span=node.span.merge(nodes[j].span)))
            j += 1
        if not orderings:
            raise OrbitalSyntaxError("'order-by' clause requires at least one ordering", keyword.span)

    return Query(source, tuple(joins), many('select'), one('where'), many('group-by'), one('having'),
                 tuple(orderings), one('limit'), one('offset'), span=form.span)


#: The Orbe ORM forms (sections 15-16): ``model``, ``extend``, ``field`` and the ``join`` query.
#: A model body allows every type member plus ``field``.
orbe_extension = Extension('orbe', requires=[CORE])
orbe_extension.body('model', extends=['type'])
orbe_extension.form('model', kind=FormKind.DECLARATION)(_model)
orbe_extension.form('extend', kind=FormKind.DECLARATION)(_extend)
orbe_extension.form('field', kind=FormKind.MEMBER, decoratable=True, bodies=['model'])(_field)
orbe_extension.form('join')(_query)

#: Extensions installed by :func:`default_registry`: objects or module paths.
DEFAULT_EXTENSIONS: tuple[Union[Extension, str], ...] = (orbe_extension,)


def default_registry(extensions: Iterable[Union[Extension, str]] = ()) -> FormRegistry:
    """
    The core language, the :data:`DEFAULT_EXTENSIONS` and any further
    ``extensions`` (objects or module paths such as ``'acme.orbital.menus'``).
    """
    registry = core_registry()
    for extension in (*DEFAULT_EXTENSIONS, *extensions):
        registry.install(extension)
    return registry


def parse(source: str, filename: str = '<orbital>', registry: Optional[FormRegistry] = None) -> Program:
    """Parse Orbital source into a :class:`Program`."""
    return Parser(registry).parse(source, filename)


# ---------------------------------------------------------------------------
# Python AST backend
# ---------------------------------------------------------------------------

class OrbitalCompileError(OrbitalSyntaxError):
    """Raised when a parsed form has no Python expression equivalent."""


_ARITHMETIC = {'+': ast.Add, '-': ast.Sub, '*': ast.Mult, '/': ast.Div, '%': ast.Mod}
_UNARY = {'+': ast.UAdd, '-': ast.USub}
_COMPARISON = {'=': ast.Eq, '==': ast.Eq, '!=': ast.NotEq,
               '<': ast.Lt, '<=': ast.LtE, '>': ast.Gt, '>=': ast.GtE}
# Orbital builtin functions: name -> (minimum, maximum) positional arguments.
# Calls compile to a reserved runtime name (see builtin_python_name) that user code
# cannot spell, so a builtin is never silently replaced by a Python function of the
# same name. orun.orbital.runtime.namespace() binds the implementations.
BUILTIN_FUNCTIONS = {
    'round': (1, 2),  # (round value [digits]) -> Decimal, half away from zero
    'max': (1, None),  # (max collection) or (max a b ...)
    'min': (1, None),  # (min collection) or (min a b ...)
    'count': (1, 1),  # (count collection) -> int, nulls not counted
    'sum': (1, 1),  # (sum collection) -> int or Decimal, null when empty
    'avg': (1, 1),  # (avg collection) -> Decimal, null when empty
}

# Runtime helpers the compiler emits itself; not callable by name from Orbital code.
# 'decimal' builds fractional literals; 'divide' implements '/' without producing floats.
RUNTIME_HELPERS = frozenset({'decimal', 'divide'})


def builtin_python_name(name: str) -> str:
    """Reserved Python name of an Orbital builtin: ``round`` -> ``__orbital_round__``."""
    return f"__orbital_{name.replace('-', '_')}__"


_STATEMENT_FORMS = {
    While: "'while' is a statement and has no expression form",
    For: "'for' is a statement and has no expression form; use 'collect'",
    Query: "'join' queries must be compiled by the ORM query compiler",
    Function: 'declarations cannot be compiled as expressions',
    TypeDefinition: 'declarations cannot be compiled as expressions',
    ModelDefinition: 'declarations cannot be compiled as expressions',
    ModelExtension: 'declarations cannot be compiled as expressions',
}


def python_name(name: str, span: Optional[Span] = None) -> str:
    """
    Map an Orbital identifier to a Python identifier: kebab-case becomes
    snake_case and Python keywords get a trailing underscore. Dunder-style
    names are rejected so a member path cannot reach Python internals.
    """
    py = name.replace('-', '_')
    if py.startswith('__'):
        raise OrbitalCompileError(f"identifier {name!r} is not allowed: names starting with '__' "
                                  f"are reserved for the runtime", span)
    return py + '_' if keyword.iskeyword(py) else py


def _locate(node: ast.AST, span: Optional[Span]) -> ast.AST:
    if span is not None and isinstance(node, (ast.expr, ast.keyword, ast.arg)):
        node.lineno, node.col_offset = span.start.line, span.start.column - 1
        node.end_lineno, node.end_col_offset = span.end.line, span.end.column - 1
    return node


class _PythonExpressionCompiler:
    def __init__(self, resolve_reference: Optional[Callable[[Reference], ast.expr]]):
        self.resolve_reference = resolve_reference

    def compile(self, node: Node) -> ast.expr:
        method = getattr(self, f'visit_{type(node).__name__}', None)
        if method is None:
            message = _STATEMENT_FORMS.get(type(node), f'{type(node).__name__} has no Python expression equivalent')
            raise OrbitalCompileError(message, node.span)
        return _locate(method(node), node.span)

    # -- atoms ----------------------------------------------------------------

    def visit_Literal(self, node: Literal) -> ast.expr:
        if node.kind == TokenKind.INTEGER:
            return ast.Constant(int(node.text))
        if node.kind == TokenKind.DECIMAL:
            # Fractional numbers are exact decimals by default: 12.50 -> Decimal('12.50').
            return ast.Call(ast.Name(builtin_python_name('decimal'), ast.Load()), [ast.Constant(node.text)], [])
        return ast.Constant(node.value)  # string, boolean, null

    def visit_Path(self, node: Path, ctx: Optional[ast.expr_context] = None) -> ast.expr:
        # Both '->' (instance member) and '.' (qualified access) become attribute access.
        names = [python_name(name, node.span) for name in node.names]
        result: ast.expr = ast.Name(names[0], ast.Load() if len(names) > 1 or ctx is None else ctx)
        for i, name in enumerate(names[1:], 2):
            result = ast.Attribute(result, name, ctx if (ctx is not None and i == len(names)) else ast.Load())
        return result

    def visit_Reference(self, node: Reference) -> ast.expr:
        if self.resolve_reference is None:
            raise OrbitalCompileError(f"registry reference '#{node.name}' needs a resolve_reference callback",
                                      node.span)
        result = self.resolve_reference(node)
        if not isinstance(result, ast.expr):
            raise TypeError(f'resolve_reference must return an ast.expr, got {type(result).__name__}')
        return result

    # -- calls and operators --------------------------------------------------

    def visit_Call(self, node: Call) -> ast.expr:
        if isinstance(node.head, Operator):
            return self.operator(node)
        if node.head.is_simple and node.head.text in ('and', 'or', 'not'):
            return self.logical(node)
        if node.head.is_simple and node.head.text in BUILTIN_FUNCTIONS:
            return self.builtin(node)
        args = [self.compile(arg) for arg in node.args]
        keywords = [_locate(ast.keyword(python_name(kw.name, kw.span), self.compile(kw.value)), kw.span)
                    for kw in node.kwargs]
        return ast.Call(self.visit_Path(node.head), args, keywords)

    def builtin(self, node: Call) -> ast.expr:
        name = node.head.text
        minimum, maximum = BUILTIN_FUNCTIONS[name]
        if node.kwargs:
            raise OrbitalCompileError(f"builtin '{name}' does not accept named arguments", node.span)
        if len(node.args) < minimum or (maximum is not None and len(node.args) > maximum):
            if maximum is None:
                expected = f'at least {minimum}'
            else:
                expected = str(minimum) if minimum == maximum else f'{minimum} to {maximum}'
            noun = 'argument' if expected.endswith(' 1') or expected == '1' else 'arguments'
            raise OrbitalCompileError(f"builtin '{name}' takes {expected} {noun}, got {len(node.args)}",
                                      node.span)
        func = _locate(ast.Name(builtin_python_name(name), ast.Load()), node.head.span)
        return ast.Call(func, [self.compile(arg) for arg in node.args], [])

    def operator(self, node: Call) -> ast.expr:
        op = node.head.symbol
        if node.kwargs:
            raise OrbitalCompileError(f"operator '{op}' does not accept named arguments", node.span)
        operands = [self.compile(arg) for arg in node.args]
        if op in _ARITHMETIC:
            if len(operands) == 1 and op in _UNARY:
                return ast.UnaryOp(_UNARY[op](), operands[0])
            if len(operands) < 2:
                raise OrbitalCompileError(f"operator '{op}' requires at least two operands", node.span)
            result = operands[0]
            for operand in operands[1:]:  # left fold: (- a b c) == (a - b) - c
                if op == '/':
                    # Python's int / int is a float; the runtime divides as decimals instead.
                    divide = ast.Name(builtin_python_name('divide'), ast.Load())
                    result = ast.Call(divide, [result, operand], [])
                else:
                    result = ast.BinOp(result, _ARITHMETIC[op](), operand)
            return result
        if op in _COMPARISON:
            if len(operands) < 2 or (op == '!=' and len(operands) != 2):
                expected = 'exactly two' if op == '!=' else 'at least two'
                raise OrbitalCompileError(f"operator '{op}' requires {expected} operands", node.span)
            # Chained comparisons follow Python: (< a b c) == a < b < c
            return ast.Compare(operands[0], [_COMPARISON[op]() for _ in operands[1:]], operands[1:])
        raise OrbitalCompileError(f"operator '{op}' has no defined Python translation", node.head.span)

    def logical(self, node: Call) -> ast.expr:
        name = node.head.text
        if node.kwargs:
            raise OrbitalCompileError(f"'{name}' does not accept named arguments", node.span)
        operands = [self.compile(arg) for arg in node.args]
        if name == 'not':
            if len(operands) != 1:
                raise OrbitalCompileError("'not' requires exactly one operand", node.span)
            return ast.UnaryOp(ast.Not(), operands[0])
        if len(operands) < 2:
            raise OrbitalCompileError(f"'{name}' requires at least two operands", node.span)
        return ast.BoolOp(ast.And() if name == 'and' else ast.Or(), operands)

    # -- core forms -----------------------------------------------------------

    def visit_Let(self, node: Let) -> ast.expr:
        # The type annotation is not representable in an assignment expression; the
        # type checker, not this backend, enforces it.
        return ast.NamedExpr(ast.Name(python_name(node.name, node.span), ast.Store()), self.compile(node.value))

    def visit_Set(self, node: Set) -> ast.expr:
        if not node.target.is_simple:
            raise OrbitalCompileError(f"assignment to member '{node.target.text}' is a statement "
                                      f"and has no expression form", node.span)
        return ast.NamedExpr(self.visit_Path(node.target, ast.Store()), self.compile(node.value))

    def visit_If(self, node: If) -> ast.expr:
        orelse = self.compile(node.orelse) if node.orelse is not None else ast.Constant(None)
        return ast.IfExp(self.compile(node.test), self.compile(node.then), orelse)

    def visit_Return(self, node: Return) -> ast.expr:
        raise OrbitalCompileError("'return' can only be compiled in the tail position of a lambda body", node.span)

    def visit_Await(self, node: Await) -> ast.expr:
        return ast.Await(self.compile(node.value))

    def visit_Lambda(self, node: Lambda) -> ast.expr:
        params = node.params or ()
        args = ast.arguments(
            posonlyargs=[], vararg=None, kwonlyargs=[], kw_defaults=[], kwarg=None,
            args=[_locate(ast.arg(python_name(p.name, p.span)), p.span) for p in params],
            defaults=[self.compile(p.default) for p in params if p.default is not None],
        )
        body = [self.compile(expr) for expr in node.body[:-1]] + [self.tail(node.body[-1])]
        if len(body) == 1:
            return ast.Lambda(args, body[0])
        # Several body expressions: evaluate in order, result is the last one.
        return ast.Lambda(args, ast.Subscript(ast.Tuple(body, ast.Load()), ast.Constant(-1), ast.Load()))

    def tail(self, node: Node) -> ast.expr:
        """Compile an expression in tail position, where ``return`` yields the lambda's value."""
        if isinstance(node, Return):
            return _locate(self.compile(node.value) if node.value is not None else ast.Constant(None), node.span)
        if isinstance(node, If):
            orelse = self.tail(node.orelse) if node.orelse is not None else ast.Constant(None)
            return _locate(ast.IfExp(self.compile(node.test), self.tail(node.then), orelse), node.span)
        return self.compile(node)

    def visit_Collect(self, node: Collect) -> ast.expr:
        # Bindings nest left to right, like Python comprehension clauses.
        generators = [ast.comprehension(ast.Name(python_name(b.name, b.span), ast.Store()),
                                        self.compile(b.iterable), [], 0) for b in node.bindings]
        if node.when is not None:
            generators[-1].ifs.append(self.compile(node.when))
        return ast.ListComp(self.compile(node.result), generators)


def compile_expression(expression: Union[str, Node], filename: str = '<orbital>', *,
                       registry: Optional[FormRegistry] = None,
                       resolve_reference: Optional[Callable[[Reference], ast.expr]] = None) -> ast.Expression:
    """
    Compile one Orbital expression into a Python :class:`ast.Expression`.

    ``expression`` is Orbital source containing exactly one expression, or an
    already-parsed expression node. The result can be passed to
    ``compile(tree, filename, 'eval')``.

    - Identifiers map through :func:`python_name` (``customer-name`` -> ``customer_name``).
    - Numbers with a fractional part are exact decimals (``12.50`` -> ``Decimal('12.50')``)
      and ``/`` never produces a float. Builtins (``round``) and these helpers are
      reserved names bound by :func:`orun.orbital.runtime.namespace`.
    - ``#references`` are resolved by ``resolve_reference``, which returns an
      ``ast.expr``; without it a reference is an error.
    - Statement forms (``while``, ``for``, member ``set``, declarations) and
      ``join`` queries have no expression form and raise :class:`OrbitalCompileError`.

    The output is not a security boundary: run it only through the authorized
    Orbe runtime with an allow-listed namespace.
    """
    if isinstance(expression, str):
        program = parse(expression, filename, registry)
        if len(program.body) != 1:
            raise OrbitalCompileError(f'expected exactly one expression, found {len(program.body)} top-level forms',
                                      program.span)
        expression = program.body[0]
    tree = ast.Expression(_PythonExpressionCompiler(resolve_reference).compile(expression))
    return ast.fix_missing_locations(tree)
