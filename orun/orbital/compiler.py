"""
Compile whole Orbital programs into Python modules.

:func:`orun.orbital.parser.compile_expression` compiles one expression; this
module compiles a :class:`~orun.orbital.parser.Program` (an ``.orb`` file) into
an :class:`ast.Module`, which :mod:`orun.orbital.importer` executes as a Python
module.

========================================  ======================================
Orbital                                   Python
========================================  ======================================
``(fn name (a: int) body...)``            ``def name(a): ...``
``(async fn ...)``                        ``async def ...``
``(type Name member...)``                 ``class Name(OrbitalObject): ...``
``(fn ...)`` inside a type                method, with an implicit ``self``
``(static fn ...)`` inside a type         ``@staticmethod``
``(property x: T init)``                  class attribute ``x = init``
``(property x: T (get ...) (set ...))``   ``x = property(getter, setter)``
``(let x v)`` / ``(set x v)``             ``x = v``
``(set self->x v)``                       ``self.x = v``
``(if c a b)`` as a statement             ``if c: a`` / ``else: b``
``(while c body...)``                     ``while c: ...``
``(for (a in xs) (b in ys) body...)``     nested ``for`` loops
``(return v)``                            ``return v``
``(@name)`` / ``(@name args...)``         ``@name`` / ``@name(args...)``
========================================  ======================================

Names follow :func:`~orun.orbital.parser.python_name` (``calculate-total`` ->
``calculate_total``). Type annotations, property metadata (``:label ...``) and
return types are Orbital-level information and are not emitted.
"""
from __future__ import annotations

import ast
from typing import Callable, Optional, Union

from orun.orbital.parser import (
    For, FormRegistry, Function, If, Lambda, Let, Node, OrbitalCompileError, Program, Property,
    Reference, Return, Set, TypeDefinition, While, _locate, _PythonExpressionCompiler, builtin_python_name,
    parse, python_name,
)

__all__ = ['compile_module']


def _make(cls, **fields) -> ast.AST:
    # type_params exists on def/class nodes from Python 3.12 on.
    if 'type_params' in cls._fields:
        fields.setdefault('type_params', [])
    return cls(**fields)


def _helper(name: str) -> ast.Name:
    return ast.Name(builtin_python_name(name), ast.Load())


class _PythonModuleCompiler(_PythonExpressionCompiler):
    # -- program ----------------------------------------------------------------

    def module(self, program: Program) -> ast.Module:
        body: list[ast.stmt] = []
        for node in program.body:
            body.extend(self.top_level(node))
        return ast.Module(body, type_ignores=[])

    def top_level(self, node: Node) -> list[ast.stmt]:
        if isinstance(node, Function):
            return [self.function(node, method=False)]
        if isinstance(node, TypeDefinition):
            return [self.type_definition(node)]
        return self.statement(node)

    # -- statements -------------------------------------------------------------

    def statement(self, node: Node) -> list[ast.stmt]:
        """Compile a node in statement position."""
        handler = getattr(self, f'stmt_{type(node).__name__}', None)
        if handler is not None:
            return [_locate(stmt, node.span) for stmt in handler(node)]
        if getattr(self, f'visit_{type(node).__name__}', None) is None:
            cls = type(node)
            message = (getattr(cls, 'module_compile_error', None) or getattr(cls, 'compile_error', None)
                       or f'{cls.__name__} cannot be compiled to Python')
            raise OrbitalCompileError(message, node.span)
        return [_locate(ast.Expr(self.compile(node)), node.span)]

    def statements(self, nodes) -> list[ast.stmt]:
        return [stmt for node in nodes for stmt in self.statement(node)]

    def stmt_Let(self, node: Let) -> list[ast.stmt]:
        target = ast.Name(python_name(node.name, node.span), ast.Store())
        return [ast.Assign([target], self.compile(node.value))]

    def stmt_Set(self, node: Set) -> list[ast.stmt]:
        return [ast.Assign([self.visit_Path(node.target, ast.Store())], self.compile(node.value))]

    def stmt_If(self, node: If) -> list[ast.stmt]:
        orelse = self.statement(node.orelse) if node.orelse is not None else []
        return [ast.If(self.compile(node.test), self.statement(node.then), orelse)]

    def stmt_While(self, node: While) -> list[ast.stmt]:
        return [ast.While(self.compile(node.test), self.statements(node.body), [])]

    def stmt_For(self, node: For) -> list[ast.stmt]:
        # Bindings nest left to right, like collect: the last binding is the innermost loop.
        body = self.statements(node.body)
        for binding in reversed(node.bindings):
            target = ast.Name(python_name(binding.name, binding.span), ast.Store())
            body = [_locate(ast.For(target, self.compile(binding.iterable), body, []), binding.span)]
        return body

    def stmt_Return(self, node: Return) -> list[ast.stmt]:
        return [ast.Return(self.compile(node.value) if node.value is not None else None)]

    def tail_statements(self, nodes) -> list[ast.stmt]:
        """
        A body whose last expression is its result (lambdas, accessors): compile
        it as statements that return that result.
        """
        body = self.statements(nodes[:-1])
        last = nodes[-1]
        if isinstance(last, Return):
            body.extend(self.statement(last))
        elif isinstance(last, If):
            orelse = self.tail_statements([last.orelse]) if last.orelse is not None else []
            body.append(_locate(ast.If(self.compile(last.test), self.tail_statements([last.then]), orelse),
                                last.span))
        elif isinstance(last, (Let, Set)):
            body.extend(self.statement(last))  # the result is the assigned value
            target = ast.Name(python_name(last.name, last.span), ast.Load()) if isinstance(last, Let) \
                else self.visit_Path(last.target)
            body.append(_locate(ast.Return(target), last.span))
        elif isinstance(last, (While, For)):
            body.extend(self.statement(last))  # no value
        else:
            body.append(_locate(ast.Return(self.compile(last)), last.span))
        return body

    # -- declarations -----------------------------------------------------------

    def decorator(self, node) -> ast.expr:
        name = _locate(ast.Name(python_name(node.name, node.span), ast.Load()), node.span)
        if not node.args and not node.kwargs:
            return name  # (@transaction) -> @transaction
        keywords = [_locate(ast.keyword(python_name(kw.name, kw.span), self.compile(kw.value)), kw.span)
                    for kw in node.kwargs]
        return _locate(ast.Call(name, [self.compile(arg) for arg in node.args], keywords), node.span)

    def arguments(self, params, *, self_param: bool) -> ast.arguments:
        args = [ast.arg('self')] if self_param else []
        args += [_locate(ast.arg(python_name(p.name, p.span)), p.span) for p in params]
        return ast.arguments(posonlyargs=[], args=args, vararg=None, kwonlyargs=[], kw_defaults=[], kwarg=None,
                             defaults=[self.compile(p.default) for p in params if p.default is not None])

    def function(self, node: Function, *, method: bool) -> ast.stmt:
        if node.is_static and not method:
            raise OrbitalCompileError(f"'static' is only valid for functions inside a type; "
                                      f"remove it from '{node.name}'", node.span)
        decorators = [self.decorator(d) for d in node.decorators]
        if node.is_static:
            decorators.insert(0, _helper('staticmethod'))
        cls = ast.AsyncFunctionDef if node.is_async else ast.FunctionDef
        return _locate(_make(cls, name=python_name(node.name, node.span),
                             args=self.arguments(node.params, self_param=method and not node.is_static),
                             body=self.statements(node.body), decorator_list=decorators, returns=None),
                       node.span)

    def type_definition(self, node: TypeDefinition) -> ast.stmt:
        properties = [m for m in node.members if isinstance(m, Property)]
        body: list[ast.stmt] = [ast.Assign(
            [ast.Name('__orbital_properties__', ast.Store())],
            ast.Tuple([ast.Constant(python_name(p.name, p.span)) for p in properties], ast.Load()))]
        for member in node.members:
            if isinstance(member, Function):
                body.append(self.function(member, method=True))
            elif isinstance(member, Property):
                body.extend(self.property(member))
            else:
                body.extend(self.statement(member))  # let: a class attribute
        return _locate(_make(ast.ClassDef, name=python_name(node.name, node.span), bases=[_helper('object')],
                             keywords=[], body=body, decorator_list=[self.decorator(d) for d in node.decorators]),
                       node.span)

    def property(self, node: Property) -> list[ast.stmt]:
        name = python_name(node.name, node.span)
        if node.getter is None and node.setter is None:
            value = self.compile(node.initializer) if node.initializer is not None else ast.Constant(None)
            return [_locate(ast.Assign([ast.Name(name, ast.Store())], value), node.span)]
        # Accessors become functions, wrapped in a Python property, then removed from the class body.
        body: list[ast.stmt] = []
        accessors: list[ast.expr] = []
        for accessor in (node.getter, node.setter):
            if accessor is None:
                accessors.append(ast.Constant(None))
                continue
            func_name = f'__orbital_{accessor.kind}_{name}__'
            func: Lambda = accessor.function
            body.append(_locate(_make(ast.FunctionDef, name=func_name,
                                      args=self.arguments(func.params or (), self_param=True),
                                      body=self.tail_statements(func.body), decorator_list=[], returns=None),
                                accessor.span))
            accessors.append(ast.Name(func_name, ast.Load()))
        body.append(_locate(ast.Assign([ast.Name(name, ast.Store())],
                                       ast.Call(_helper('property'), accessors, [])), node.span))
        names = [a.id for a in accessors if isinstance(a, ast.Name)]
        body.append(_locate(ast.Delete([ast.Name(n, ast.Del()) for n in names]), node.span))
        return body


def compile_module(program: Union[str, Program], filename: str = '<orbital>', *,
                   registry: Optional[FormRegistry] = None,
                   resolve_reference: Optional[Callable[[Reference], ast.expr]] = None) -> ast.Module:
    """
    Compile an Orbital program (source text or a parsed :class:`Program`) into
    a Python :class:`ast.Module`, ready for ``compile(tree, filename, 'exec')``.

    Run the result in a namespace from :func:`orun.orbital.runtime.namespace`,
    which binds the builtins and helpers the compiled code refers to.
    """
    if isinstance(program, str):
        program = parse(program, filename, registry)
    tree = _PythonModuleCompiler(resolve_reference).module(program)
    return ast.fix_missing_locations(tree)
