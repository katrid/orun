"""
Tests for the Orbital language front end (orun/orbital).

Pure unit tests: no settings, database or app registry are needed. Run them
from the tests directory with the repository root on the path:

    cd tests && PYTHONPATH=.. python -m unittest discover -s test_orbital -t .

The model forms (orun.orbital.models) are tested in test_models.py.

Expected PostgreSQL results are hardcoded (taken from PostgreSQL's
round(numeric, int) and aggregates), so no server is required.
"""
import ast
import contextlib
import io
import math
from decimal import Decimal
from unittest import TestCase

from orun.orbital import math as orbital_math
from orun.orbital import models
from orun.orbital import parser as p
from orun.orbital.runtime import BUILTINS, HELPERS, namespace


def evaluate(source, **names):
    """Compile an Orbital expression and evaluate it in a runtime namespace."""
    code = compile(p.compile_expression(source), '<orbital>', 'eval')
    return eval(code, namespace(**names))


class Record:
    def __init__(self, **fields):
        self.__dict__.update(fields)


# ---------------------------------------------------------------------------
# Lexer
# ---------------------------------------------------------------------------

class TokenizeTests(TestCase):
    def kinds(self, source):
        return [(t.kind, t.text) for t in p.tokenize(source)]

    def test_atoms(self):
        self.assertEqual(self.kinds('42 -12 12.50 "Cliente" true false null'), [
            ('integer', '42'), ('integer', '-12'), ('decimal', '12.50'), ('string', '"Cliente"'),
            ('boolean', 'true'), ('boolean', 'false'), ('null', 'null'),
        ])

    def test_literal_values(self):
        tokens = p.tokenize('42 12.50 "a\\nb\\u00e9" true false null')
        # numbers keep their source text; strings use JSON escapes
        self.assertEqual([t.value for t in tokens], ['42', '12.50', 'a\nb\u00e9', True, False, None])

    def test_single_and_double_quoted_strings(self):
        cases = {
            '"Cliente"': 'Cliente',
            "'Cliente'": 'Cliente',
            '''"it's"''': "it's",  # the other quote needs no escape
            """'say "hi"'""": 'say "hi"',
            r"'it\'s'": "it's",  # \' is an escape in both kinds
            r'''"it\'s"''': "it's",
            r'''"say \"hi\""''': 'say "hi"',
            r"'say \"hi\"'": 'say "hi"',
            r"'a\nb\t\u00e9'": 'a\nb\t\u00e9',  # JSON escapes
            r"'\ud83d\ude00'": '\U0001F600',  # surrogate pair
            r"'\uD83D\uDE00'": '\U0001F600',  # hex digits in either case
            r"'\ud800\udc00 \udbff\udfff'": '\U00010000 \U0010FFFF',  # first and last pairs
            r"'\ud83d\ud83d\ude00'": '\ud83d\U0001F600',  # lone high surrogate, then a pair
            r"'\ude00\ud83d'": '\ude00\ud83d',  # reversed: two lone surrogates, kept as is
            r"'\ud7ff\udc00'": '\ud7ff\udc00',  # \ud7ff is not a high surrogate
            r"'\\'": '\\',
            r"'\\\''": "\\'",  # escaped backslash, then an escaped quote
            r'''"\\'"''': "\\'",  # escaped backslash, then a plain quote
            "''": '',
            '""': '',
        }
        for source, value in cases.items():
            with self.subTest(source=source):
                tokens = p.tokenize(source)
                self.assertEqual(len(tokens), 1)
                self.assertEqual((tokens[0].kind, tokens[0].value, tokens[0].text), ('string', value, source))

    def test_single_quotes_in_forms(self):
        tokens = p.tokenize("(f 'a' :label 'Name' \"x\")")
        self.assertEqual([(t.kind, t.value) for t in tokens if t.kind in ('string', 'keyword')],
                         [('string', 'a'), ('keyword', 'label'), ('string', 'Name'), ('string', 'x')])
        self.assertIs(evaluate("(= state 'draft')", state='draft'), True)
        self.assertEqual(p.parse("(let label 'Pedidos')").body[0].value, p.Literal('string', 'Pedidos', "'Pedidos'"))

    def test_symbols_and_paths(self):
        self.assertEqual(self.kinds('customer-name self.total Partner.get event.next a-b.c x-1'), [
            ('symbol', 'customer-name'), ('symbol', 'self.total'), ('symbol', 'Partner.get'),
            ('symbol', 'event.next'), ('symbol', 'a-b.c'), ('symbol', 'x-1'),
        ])

    def test_arrow_member_access_is_rejected(self):
        for source in ('self->total', '(set self->state "x")', 'self.customer->name'):
            with self.subTest(source=source):
                with self.assertRaises(p.OrbitalSyntaxError) as cm:
                    p.tokenize(source)
                self.assertIn("member access uses '.'", str(cm.exception))

    def test_prefixed_atoms(self):
        tokens = p.tokenize('#res-partner @event')
        self.assertEqual([(t.kind, t.value) for t in tokens], [('reference', 'res-partner'), ('decorator', 'event')])

    def test_minus_sign_versus_operator(self):
        self.assertEqual(self.kinds('-1 - x'), [('integer', '-1'), ('operator', '-'), ('symbol', 'x')])

    def test_operators(self):
        ops = '+ - * / % = != == < <= > >= => |>'
        self.assertEqual([t.text for t in p.tokenize(ops)], ops.split())
        self.assertTrue(all(t.kind == 'operator' for t in p.tokenize(ops)))

    def test_colon_versus_keyword(self):
        # A colon attached to the previous token is punctuation; ':name' after a space is a keyword.
        self.assertEqual(self.kinds('(a: int b:int):bool :kw'), [
            ('lparen', '('), ('symbol', 'a'), ('colon', ':'), ('symbol', 'int'), ('symbol', 'b'),
            ('colon', ':'), ('symbol', 'int'), ('rparen', ')'), ('colon', ':'), ('symbol', 'bool'),
            ('keyword', ':kw'),
        ])
        self.assertEqual(self.kinds('(:kw 1)')[1], ('keyword', ':kw'))

    def test_comments_and_whitespace(self):
        self.assertEqual(self.kinds('; header\n(a ; trailing\n  b)'),
                         [('lparen', '('), ('symbol', 'a'), ('symbol', 'b'), ('rparen', ')')])

    def test_spans(self):
        token = p.tokenize('(a\n  bc)', 'demo.orb')[2]
        self.assertEqual((token.span.start.line, token.span.start.column), (2, 3))
        self.assertEqual((token.span.end.line, token.span.end.column), (2, 5))
        self.assertEqual(token.span.filename, 'demo.orb')

    def test_errors(self):
        cases = {
            '"abc': 'unterminated',
            '"a\\q"': 'JSON',
            "'abc": 'unterminated',
            "'abc\"": 'unterminated',  # the other quote does not close it
            "'\\'": 'unterminated',  # \' is escaped, so nothing closes it
            "'a\\q'": 'JSON',
            "'line\nbreak'": 'unterminated',  # newlines must be escaped
            "'x'y": 'delimiter',
            '12abc': 'delimiter',
            '"a"b': 'delimiter',
            '1.2.3': 'delimiter',
            'x->': 'delimiter',
            '#a.b': 'qualified references',
            '# a': "'#' must be immediately followed",
            '@ a': "'@' must be immediately followed",
            '$': 'unexpected character',
        }
        for source, fragment in cases.items():
            with self.subTest(source=source):
                with self.assertRaises(p.OrbitalSyntaxError) as cm:
                    p.tokenize(source)
                self.assertIn(fragment, str(cm.exception))

    def test_error_location(self):
        with self.assertRaises(p.OrbitalSyntaxError) as cm:
            p.tokenize('(a\n  "x)', 'demo.orb')
        self.assertTrue(str(cm.exception).startswith('demo.orb:2:3:'))
        self.assertIsInstance(cm.exception, SyntaxError)


# ---------------------------------------------------------------------------
# Reader
# ---------------------------------------------------------------------------

class ReaderTests(TestCase):
    def test_generic_lists(self):
        # The reader accepts lists without a symbolic head and empty lists.
        nodes = p.read('() (:kw) (1 2) (a (b : c))')
        self.assertEqual(len(nodes), 4)
        self.assertEqual(nodes[0].items, ())
        self.assertEqual(nodes[1].items[0].kind, 'keyword')
        self.assertEqual(nodes[3].items[1].items[1].kind, 'colon')

    def test_list_span(self):
        node = p.read('  (a\n b)')[0]
        self.assertEqual((node.span.start.line, node.span.start.column), (1, 3))
        self.assertEqual((node.span.end.line, node.span.end.column), (2, 4))

    def test_unbalanced(self):
        with self.assertRaisesRegex(p.OrbitalSyntaxError, 'unclosed'):
            p.read('(a (b)')
        with self.assertRaisesRegex(p.OrbitalSyntaxError, "unexpected '\\)'"):
            p.read('a)')

    def test_deep_nesting(self):
        depth = 5000  # iterative reader: no recursion limit
        node = p.read('(' * depth + ')' * depth)[0]
        self.assertIsInstance(node, p.SList)


# ---------------------------------------------------------------------------
# Semantic parser
# ---------------------------------------------------------------------------

# Examples from docs/orbital/grammar.md (wrapped in a function where they use return/await).
# The model, extend and join examples are in test_models.py.
GRAMMAR_EXAMPLES = [
    '42 -12 12.50 "Cliente" true null customer-name #res-partner self.total Partner.get event.next',
    '(fn add (a: int b: int): int\n    (return (+ a b)))',
    '(let quantity 10) (let price 25.50) (let total (* quantity price))',
    '(let quantity: int 10) (let total: decimal 0) (let customer: #res-partner (get-customer))',
    '(set quantity (+ quantity 1)) (set total (* quantity price)) (set self.state "approved")',
    '(+ a b) (- a b) (- a) (* quantity price) (/ total quantity) (% number 2)',
    '(= state "draft") (!= state "cancelled") (> total 1000) (>= quantity 10) (< price limit) (<= q a)',
    '(and active (> total 0)) (or approved authorized) (not cancelled)',
    '(fn f () (if (> total limit) (return "approval-required") (return "approved")))',
    '(fn f () (if (not active) (return)))',
    '(typeof total)',
    '(fn calculate-total (quantity: int price: decimal): decimal\n    (return (* quantity price)))',
    '(calculate-total 10 25.50)',
    '(fn calculate-discount (total: decimal rate: decimal = 0.10): decimal\n    (return (* total rate)))',
    '(static fn validate (value: decimal): bool\n    (return (> value 0)))',
    '(async fn find-partner (id: int): #res-partner\n    (return (await (Partner.get id))))',
    '(=> (x: int) (* x 2)) (=> (a: decimal b: decimal) (+ a b)) (=> self.total)',
    '(let i 0)\n(while (< i 10)\n    (set i (+ i 1)))',
    '(for (item in items)\n    (set total (+ total item.total)))',
    '(let totals\n    (collect (item in items)\n        (when (> item.total 0))\n        item.total))',
    '(type Money\n    (property amount: decimal 0)\n    (property currency: string "BRL"))',
    '(type Line (property total: decimal\n    (get (=> (* self.quantity self.price)))))',
    '(@transaction)\n(fn approve ()\n    (set self.state "approved"))\n\n'
    '(@event)\n(fn confirm ()\n    (set self.state "confirmed"))',
]


class ParserTests(TestCase):
    def parse_one(self, source):
        program = p.parse(source)
        self.assertEqual(len(program.body), 1)
        return program.body[0]

    def test_grammar_examples(self):
        for source in GRAMMAR_EXAMPLES:
            with self.subTest(source=source[:50]):
                self.assertIsInstance(p.parse(source), p.Program)

    def test_atoms(self):
        body = p.parse('42 12.50 "x" null self.customer.name #res-partner').body
        self.assertEqual(body[0], p.Literal('integer', '42', '42'))
        self.assertEqual(body[1], p.Literal('decimal', '12.50', '12.50'))
        self.assertEqual(body[2], p.Literal('string', 'x', '"x"'))
        self.assertEqual(body[3], p.Literal('null', None, 'null'))
        self.assertEqual(body[4], p.Path('self.customer.name', ('self', 'customer', 'name')))
        self.assertEqual(body[5], p.Reference('res-partner'))

    def test_call_with_named_arguments(self):
        node = self.parse_one('(search #res-partner 10 :order "name" :active true)')
        self.assertIsInstance(node, p.Call)
        self.assertEqual(node.head.text, 'search')
        self.assertEqual(len(node.args), 2)
        self.assertEqual([kw.name for kw in node.kwargs], ['order', 'active'])

    def test_operator_call(self):
        node = self.parse_one('(>= a 1)')
        self.assertEqual(node.head, p.Operator('>='))

    def test_let_and_set(self):
        let = self.parse_one('(let customer: #res-partner (get-customer))')
        self.assertEqual((let.name, let.type), ('customer', p.TypeRef(p.Reference('res-partner'))))
        set_ = self.parse_one('(set self.state "approved")')
        self.assertEqual(set_.target.text, 'self.state')

    def test_function(self):
        fn = self.parse_one('(static async fn find (id: int rate: decimal = 0.10): (list #sale-order)\n'
                            '    (let x 1) (return (await (get id))))')
        self.assertEqual(fn.name, 'find')
        self.assertTrue(fn.is_static and fn.is_async)
        self.assertEqual([prm.name for prm in fn.params], ['id', 'rate'])
        self.assertIsNone(fn.params[0].default)
        self.assertEqual(fn.params[1].default, p.Literal('decimal', '0.10', '0.10'))
        self.assertEqual(fn.returns, p.TypeApply('list', (p.TypeRef(p.Reference('sale-order')),)))
        self.assertEqual(len(fn.body), 2)

    def test_parameterized_type(self):
        let = self.parse_one('(let amount: (decimal 15 2) 0)')
        self.assertEqual(let.type, p.TypeApply('decimal', (p.Literal('integer', '15', '15'),
                                                            p.Literal('integer', '2', '2'))))

    def test_decorators(self):
        fn = self.parse_one('(@event "order-approved" :priority 1)\n(@transaction)\n(fn approve () 1)')
        self.assertEqual([d.name for d in fn.decorators], ['event', 'transaction'])
        self.assertEqual(fn.decorators[0].args, (p.Literal('string', 'order-approved', '"order-approved"'),))
        self.assertEqual(fn.decorators[0].kwargs[0].name, 'priority')

    def test_lambda_parameter_detection(self):
        self.assertEqual(len(self.parse_one('(=> (x: int) x)').params), 1)
        self.assertEqual(self.parse_one('(=> () 1)').params, ())
        # A leading list whose second token is not a colon is a body expression.
        node = self.parse_one('(=> (f x) 2)')
        self.assertIsNone(node.params)
        self.assertEqual(len(node.body), 2)

    def test_loops(self):
        loop = self.parse_one('(for (a in xs) (b in ys) (f a b))')
        self.assertEqual([b.name for b in loop.bindings], ['a', 'b'])
        collect = self.parse_one('(collect (i in items) (when (> i 0)) i)')
        self.assertIsNotNone(collect.when)
        self.assertEqual(collect.result, p.Path('i', ('i',)))
        self.assertIsInstance(self.parse_one('(while (< i 10) (set i (+ i 1)))'), p.While)

    def test_type_and_properties(self):
        typ = self.parse_one('(type Line\n'
                             '    (property qty: int 1 :label "Quantity")\n'
                             '    (property total: decimal\n'
                             '        (get (=> (* self.qty 2)))\n'
                             '        (set (=> (v: decimal) v))))')
        qty, total = typ.members
        self.assertEqual(qty.initializer, p.Literal('integer', '1', '1'))
        self.assertEqual(qty.kwargs[0].name, 'label')
        self.assertIsNone(total.initializer)
        self.assertEqual((total.getter.kind, total.setter.kind), ('get', 'set'))

    def test_errors(self):
        cases = [
            ('(fn f (a) 1)', 'type annotation'),
            ('(fn f (a: int = 1 b: int) 1)', 'follows a parameter with a default'),
            ('(fn f (a: int a: int) 1)', 'duplicate parameter'),
            ('(fn f 1)', 'parameter list'),
            ('(fn f ())', 'at least one body'),
            ('(fn f (): 1)', 'type name'),
            ('(async static fn f () 1)', 'modifier order'),
            ('(return 1)', 'only valid inside a function'),
            ('(fn f () (await x))', "'await' is only valid"),
            ('(async fn f () (=> (await x)))', "'await' is only valid"),  # lambdas are synchronous
            ('(let true 1)', 'reserved'),
            ('(let a b c)', "malformed 'let'"),
            ('(set #x 1)', 'must be a path'),
            ('(if a)', "malformed 'if'"),
            ('(f :a 1 2)', 'positional argument after'),
            ('(f :a 1 :a 2)', 'duplicate named'),
            ('(f :a)', 'has no value'),
            ('(@event) (let x 1)', 'decorators cannot be applied'),
            ('(@event)', 'not followed'),
            ('(property x: int)', 'only valid inside a type or model'),
            ('(type T (property x: int 1 2))', 'single initializer'),
            ('(type T (property x: int (get (=> 1)) (get (=> 2))))', 'duplicate'),
            ('(type T (property x: int (get 1)))', 'must wrap a lambda'),
            ('(f (fn g () 1))', 'not as an expression'),
            ('(collect (a in xs) 1 2)', 'exactly one result'),
            ('(for x 1)', 'iteration binding'),
            ('(#res-partner 1)', 'call head'),
            ('(1 2)', 'call head'),
            ('()', 'empty list'),
        ]
        for source, fragment in cases:
            with self.subTest(source=source):
                with self.assertRaises(p.OrbitalSyntaxError) as cm:
                    p.parse(source)
                self.assertIn(fragment, str(cm.exception))


class RegistryTests(TestCase):
    def test_core_forms_cannot_be_overridden(self):
        registry = p.default_registry()
        for head in ('let', 'fn', '=>', 'model', 'join'):
            with self.subTest(head=head), self.assertRaisesRegex(ValueError, 'cannot be overridden'):
                registry.register(head, lambda *args: None)

    def test_unknown_kind(self):
        with self.assertRaises(ValueError):
            p.FormRegistry().register('x', lambda *args: None, kind='statement')

    def test_extension_form(self):
        def handler(parser, form, ctx, decorators):
            return p.Call(p.Path('menu', ('menu',)), tuple(parser.parse_expression(i, ctx) for i in form.items[1:]))

        registry = p.default_registry()
        registry.register('menu', handler, kind=p.FormKind.DECLARATION)
        node = p.parse('(menu "Sales")', registry=registry).body[0]
        self.assertEqual(node.args, (p.Literal('string', 'Sales', '"Sales"'),))
        # a declaration form is rejected in expression position
        with self.assertRaisesRegex(p.OrbitalSyntaxError, 'not as an expression'):
            p.parse('(f (menu "Sales"))', registry=registry)

    def test_core_registry_has_no_orm_forms(self):
        node = p.parse('(model x)', registry=p.core_registry()).body[0]
        self.assertIsInstance(node, p.Call)  # a plain call without the ORM forms
        self.assertNotIn('join', p.core_registry())

    def test_registry_copy_is_independent(self):
        base = p.core_registry()
        copy = base.copy()
        copy.register('menu', lambda *args: None)
        copy.allow('type', 'menu')
        self.assertNotIn('menu', base)
        self.assertNotIn('menu', base.members('type'))


class ExtensionTests(TestCase):
    SAMPLE = 'test_orbital.sample_extension'
    MENU = ('(menu sales "Sales"\n'
            '    (let sequence 10)\n'
            '    (@visible)\n'
            '    (item orders "Orders" :action #sale-order))')

    def registry(self, *extensions):
        return p.default_registry(extensions)

    def test_default_extensions(self):
        self.assertEqual(p.default_registry().extensions, ('core', 'orun.orbital.models'))
        self.assertEqual(p.core_registry().extensions, ('core',))
        self.assertEqual(p.core_registry().get('let').owner, 'core')
        self.assertEqual(p.default_registry().get('model').owner, 'orun.orbital.models')

    def test_core_bodies(self):
        registry = p.default_registry()
        self.assertEqual(registry.members('type'), {'let', 'property', 'fn', 'static', 'async'})
        self.assertEqual(registry.members('model'), {'let', 'property', 'fn', 'static', 'async', 'field'})
        self.assertEqual(registry.bodies_of('property'), ['type', 'model'])

    def test_install_by_module_path(self):
        from test_orbital import sample_extension
        registry = self.registry(self.SAMPLE)
        self.assertEqual(registry.extensions[-1], self.SAMPLE)
        menu = p.parse(self.MENU, registry=registry).body[0]
        self.assertIsInstance(menu, sample_extension.Menu)
        let, item = menu.members
        self.assertIsInstance(let, p.Let)  # core form allowed in the extension's body
        self.assertEqual((item.name, item.kwargs[0].name), ('orders', 'action'))
        self.assertEqual(item.decorators[0].name, 'visible')

    def test_extension_forms_are_unknown_without_installing(self):
        node = p.parse('(menu sales "Sales")').body[0]
        self.assertIsInstance(node, p.Call)

    def test_member_rules(self):
        registry = self.registry(self.SAMPLE)
        cases = [
            ('(item orders "Orders")', "'item' is only valid inside a menu body"),
            ('(f (item orders "Orders"))', 'only valid inside a menu body, not as an expression'),
            ('(menu sales "Sales" (field x: int))', "'field' is not a valid member of a menu body"),
            ('(model m (item orders "Orders"))', "'item' is not a valid member of a model body"),
        ]
        for source, fragment in cases:
            with self.subTest(source=source):
                with self.assertRaises(p.OrbitalSyntaxError) as cm:
                    p.parse(source, registry=registry)
                self.assertIn(fragment, str(cm.exception))

    def test_requirements_are_installed_first(self):
        registry = self.registry('test_orbital.dependent_extension')
        self.assertEqual(registry.extensions[-2:], (self.SAMPLE, 'test_orbital.dependent_extension'))
        menu = p.parse('(menu sales "Sales" (separator) (item a "A"))', registry=registry).body[0]
        self.assertEqual(menu.members[0].value, '---')

    def test_missing_requirement(self):
        extension = p.Extension('needs-missing', requires=['no_such_orbital_extension'])
        extension.form('thing')(lambda *args: None)
        registry = p.core_registry()
        with self.assertRaisesRegex(ValueError, "requires 'no_such_orbital_extension'"):
            registry.install(extension)
        self.assertNotIn('thing', registry)
        self.assertEqual(registry.extensions, ('core',))

    def test_conflicts_are_reported_with_owner(self):
        clash_core = p.Extension('clash-core')
        clash_core.form('let')(lambda *args: None)
        with self.assertRaisesRegex(ValueError, "core form 'let' is already registered by the core language"):
            p.core_registry().install(clash_core)

        clash_ext = p.Extension('clash-ext')
        clash_ext.form('item')(lambda *args: None)
        with self.assertRaisesRegex(ValueError, f"'item' is already registered by extension '{self.SAMPLE}'"):
            self.registry(self.SAMPLE).install(clash_ext)

        clash_body = p.Extension('clash-body')
        clash_body.body('model')
        with self.assertRaisesRegex(ValueError, "body 'model' is already defined by extension 'orun.orbital.models'"):
            p.default_registry().install(clash_body)

    def test_install_is_atomic(self):
        extension = p.Extension('half')
        extension.body('half-body')
        extension.form('fresh')(lambda *args: None)
        extension.form('let')(lambda *args: None)  # conflicts after two successful steps
        registry = p.core_registry()
        with self.assertRaises(ValueError):
            registry.install(extension)
        self.assertNotIn('fresh', registry)
        self.assertFalse(registry.has_body('half-body'))
        self.assertNotIn('half', registry.extensions)

    def test_install_twice(self):
        from test_orbital import sample_extension
        registry = self.registry(self.SAMPLE)
        registry.install(sample_extension.extension)  # same object: no-op
        registry.install(self.SAMPLE)
        self.assertEqual(registry.extensions.count(self.SAMPLE), 1)
        impostor = p.Extension(self.SAMPLE)
        with self.assertRaisesRegex(ValueError, 'a different extension'):
            registry.install(impostor)

    def test_body_inheritance_is_live(self):
        # A member allowed in 'type' after 'model' was defined is allowed in models too.
        extension = p.Extension('late-member', requires=['orun.orbital.models'])
        extension.form('note', kind=p.FormKind.MEMBER, bodies=['type'])(
            lambda parser, form, ctx, decorators: p.Literal('string', 'note', '"note"'))
        registry = p.default_registry([extension])
        self.assertIn('note', registry.members('model'))
        model = p.parse('(model m (note))', registry=registry).body[0]
        self.assertEqual(model.members[0].value, 'note')

    def test_invalid_steps(self):
        unknown_body = p.Extension('unknown-body')
        unknown_body.form('x', kind=p.FormKind.MEMBER, bodies=['nowhere'])(lambda *args: None)
        with self.assertRaisesRegex(ValueError, "unknown body 'nowhere'"):
            p.core_registry().install(unknown_body)

        unknown_form = p.Extension('unknown-form')
        unknown_form.allow('type', 'nothing')
        with self.assertRaisesRegex(ValueError, "unknown form 'nothing'"):
            p.core_registry().install(unknown_form)

        unknown_parent = p.Extension('unknown-parent')
        unknown_parent.body('child', extends=['missing'])
        with self.assertRaisesRegex(ValueError, "unknown body 'missing'"):
            p.core_registry().install(unknown_parent)

    def test_module_without_extension(self):
        with self.assertRaisesRegex(TypeError, "does not define an Orbital extension"):
            p.load_extension('test_orbital')

    def test_extension_heads(self):
        from test_orbital import sample_extension
        self.assertEqual(sample_extension.extension.heads, ('menu', 'item'))
        self.assertEqual(models.extension.heads, ('model', 'extend', 'field', 'join'))


# ---------------------------------------------------------------------------
# Python AST backend
# ---------------------------------------------------------------------------

class CompileTests(TestCase):
    def unparse(self, source, **kwargs):
        return ast.unparse(p.compile_expression(source, **kwargs))

    def test_literals(self):
        self.assertEqual(evaluate('42'), 42)
        self.assertEqual(evaluate('-12'), -12)
        self.assertEqual(evaluate('"Cliente"'), 'Cliente')
        self.assertIs(evaluate('true'), True)
        self.assertIsNone(evaluate('null'))

    def test_decimal_literals(self):
        value = evaluate('12.50')
        self.assertIsInstance(value, Decimal)
        self.assertEqual(str(value), '12.50')  # keeps its written scale
        self.assertEqual(self.unparse('12.50'), "__orbital_decimal__('12.50')")

    def test_names_and_paths(self):
        self.assertEqual(self.unparse('customer-name'), 'customer_name')
        self.assertEqual(self.unparse('self.customer.name'), 'self.customer.name')
        self.assertEqual(self.unparse('Partner.get'), 'Partner.get')
        self.assertEqual(self.unparse('(from class)'), 'from_(class_)')  # Python keywords
        record = Record(customer=Record(name='ACME'))
        self.assertEqual(evaluate('self.customer.name', self=record), 'ACME')

    def test_python_name(self):
        self.assertEqual(p.python_name('credit-limit'), 'credit_limit')
        self.assertEqual(p.python_name('lambda'), 'lambda_')
        for name in ('__class__', '_-x'):
            with self.subTest(name=name), self.assertRaises(p.OrbitalCompileError):
                p.python_name(name)

    def test_arithmetic(self):
        self.assertEqual(evaluate('(+ 1 2 3)'), 6)
        self.assertEqual(evaluate('(- 10 3 2)'), 5)  # left fold
        self.assertEqual(evaluate('(- x)', x=4), -4)
        self.assertEqual(evaluate('(+ x)', x=4), 4)
        self.assertEqual(evaluate('(* 2 3)'), 6)
        self.assertEqual(evaluate('(% 7 2)'), 1)
        self.assertEqual(evaluate('(+ 0.1 0.2)'), Decimal('0.3'))
        self.assertIs(evaluate('(= (+ 0.1 0.2) 0.3)'), True)

    def test_division_never_float(self):
        cases = {'(/ 1 4)': Decimal('0.25'), '(/ 10 2)': Decimal('5'), '(/ 100 2 5)': Decimal('10'),
                 '(/ 0.2 3)': Decimal('0.06666666666666666666666666667')}
        for source, expected in cases.items():
            with self.subTest(source=source):
                value = evaluate(source)
                self.assertIsInstance(value, Decimal)
                self.assertEqual(value, expected)

    def test_decimal_field_arithmetic(self):
        record = Record(total=Decimal('1500.00'))  # DecimalField values are Decimal
        self.assertEqual(evaluate('(* self.total 0.05)', self=record), Decimal('75.0000'))

    def test_comparisons(self):
        self.assertIs(evaluate('(= state "draft")', state='draft'), True)
        self.assertIs(evaluate('(== 1 1)'), True)
        self.assertIs(evaluate('(!= 1 2)'), True)
        self.assertIs(evaluate('(< 1 2 3)'), True)  # chained
        self.assertIs(evaluate('(< 1 3 2)'), False)
        self.assertIs(evaluate('(>= 2 2)'), True)
        self.assertEqual(self.unparse('(< a b c)'), 'a < b < c')

    def test_logical(self):
        self.assertIs(evaluate('(and true (> 2 1))'), True)
        self.assertIsNone(evaluate('(or false null)'))
        self.assertIs(evaluate('(not false)'), True)
        # short-circuit: the second operand is not evaluated
        self.assertIs(evaluate('(and false (boom))', boom=lambda: 1 / 0), False)

    def test_calls(self):
        fmt = lambda value, sep='': f'{value}{sep}'
        self.assertEqual(evaluate('(fmt 1 :sep "!")', fmt=fmt), '1!')
        self.assertEqual(self.unparse('(calculate-total 10 qty :round-to 2)'), 'calculate_total(10, qty, round_to=2)')

    def test_conditional(self):
        self.assertEqual(evaluate('(if (> x 1) "big" "small")', x=5), 'big')
        self.assertIsNone(evaluate('(if false 1)'))

    def test_let_and_set(self):
        self.assertEqual(self.unparse('(let q (+ 1 2))'), '(q := (1 + 2))')
        self.assertEqual(evaluate('(let q (+ 1 2))'), 3)
        self.assertEqual(evaluate('(set total (+ total 1))', total=1), 2)

    def test_lambdas(self):
        double = evaluate('(=> (x: int) (* x 2))')
        self.assertEqual(double(21), 42)
        add = evaluate('(=> (a: decimal b: decimal = 0.10) (+ a b))')
        self.assertEqual(add(Decimal('1')), Decimal('1.10'))
        self.assertEqual(evaluate('(=> self.total)', self=Record(total=3))(), 3)
        # several body expressions: the result is the last one
        self.assertEqual(evaluate('(=> (x: int) (let y (* x 2)) (+ y 1))')(5), 11)

    def test_lambda_tail_return(self):
        sign = evaluate('(=> (x: int) (if (> x 0) (return "pos") (return "neg")))')
        self.assertEqual((sign(1), sign(-1)), ('pos', 'neg'))
        self.assertIsNone(evaluate('(=> (x: int) (return))')(1))

    def test_collect(self):
        items = [Record(total=Decimal('3')), Record(total=Decimal('0')), Record(total=Decimal('4.5'))]
        self.assertEqual(evaluate('(collect (item in items) (when (> item.total 0)) item.total)', items=items),
                         [Decimal('3'), Decimal('4.5')])
        self.assertEqual(self.unparse('(collect (a in xs) (b in ys) (+ a b))'), '[a + b for a in xs for b in ys]')

    def test_await(self):
        # await is only valid in an async function, so compile the node from a parsed body.
        node = p.parse('(async fn f () (await (fetch)))').body[0].body[0]
        self.assertEqual(ast.unparse(p.compile_expression(node)), 'await fetch()')

    def test_references(self):
        with self.assertRaisesRegex(p.OrbitalCompileError, 'resolve_reference'):
            p.compile_expression('#res-partner')
        resolve = lambda ref: ast.Call(ast.Name('env', ast.Load()), [ast.Constant(ref.name)], [])
        self.assertEqual(self.unparse('(search #res-partner :limit 5)', resolve_reference=resolve),
                         "search(env('res-partner'), limit=5)")
        with self.assertRaises(TypeError):
            p.compile_expression('#res-partner', resolve_reference=lambda ref: 'not an ast')

    def test_source_locations(self):
        tree = p.compile_expression('(+ 1\n  x)', 'demo.orb')
        name = tree.body.right
        self.assertEqual((name.lineno, name.col_offset), (2, 2))
        compile(tree, 'demo.orb', 'eval')  # valid, located AST

    def test_errors(self):
        cases = [
            ('(set self.state "x")', 'statement'),
            ('(while true 1)', "'while'"),
            ('(for (i in xs) i)', "'for'"),
            ('(fn f () 1)', 'declarations'),
            ('(model m)', 'declarations'),
            ('(join #a select x)', 'ORM'),
            ('(|> a f)', 'no defined Python'),
            ('(!= a b c)', 'exactly two'),
            ('(* a)', 'at least two'),
            ('(not a b)', 'exactly one'),
            ('(and a)', 'at least two'),
            ('(+ a :x 1)', 'named'),
            ('x.__class__', "'__'"),
            ('(__orbital_round__ 1.5)', "'__'"),
            ('(=> (return 1) 2)', 'tail position'),
            ('1 2', 'exactly one expression'),
            ('', 'exactly one expression'),
        ]
        for source, fragment in cases:
            with self.subTest(source=source):
                with self.assertRaises(p.OrbitalCompileError) as cm:
                    p.compile_expression(source)
                self.assertIn(fragment, str(cm.exception))


# ---------------------------------------------------------------------------
# Runtime
# ---------------------------------------------------------------------------

class RuntimeTests(TestCase):
    def test_every_builtin_is_implemented(self):
        self.assertEqual(BUILTINS.keys(), p.BUILTIN_FUNCTIONS.keys())
        self.assertEqual(HELPERS.keys(), p.RUNTIME_HELPERS)

    def test_namespace_has_no_python_builtins(self):
        with self.assertRaises(NameError):
            evaluate('(max-of 1 2)')  # not an Orbital builtin
        with self.assertRaises(NameError):
            evaluate('(open "x")')

    def test_builtins_require_runtime_namespace(self):
        code = compile(p.compile_expression('(round 2.5)'), '<orbital>', 'eval')
        with self.assertRaises(NameError):
            eval(code, {})  # never falls back to Python's round

    def test_builtin_not_shadowed_by_local(self):
        # A parameter named round does not replace the builtin in call position.
        func = evaluate('(=> (round: int) (round 2.5))')
        self.assertEqual(func(99), Decimal('3'))

    def test_builtin_arity(self):
        cases = {'(round)': 'takes 1 to 2 arguments', '(round 1 2 3)': 'takes 1 to 2 arguments',
                 '(count a b)': 'takes 1 argument,', '(max)': 'takes at least 1 argument,',
                 '(round 1 :digits 2)': 'named arguments'}
        for source, fragment in cases.items():
            with self.subTest(source=source):
                with self.assertRaises(p.OrbitalCompileError) as cm:
                    p.compile_expression(source)
                self.assertIn(fragment, str(cm.exception))


# ---------------------------------------------------------------------------
# Math builtins
# ---------------------------------------------------------------------------

# (value, digits) -> PostgreSQL: select round(value::numeric, digits)::text
POSTGRES_ROUND = [
    ('2.5', 0, '3'),
    ('-2.5', 0, '-3'),
    ('0.5', 0, '1'),
    ('-0.4', 0, '0'),
    ('2.4', 0, '2'),
    ('2.675', 2, '2.68'),
    ('1.005', 2, '1.01'),
    ('0.125', 2, '0.13'),
    ('1.5', 3, '1.500'),
    ('0.004', 2, '0.00'),
    ('1234.5', -2, '1200'),
    ('1250', -2, '1300'),
    ('-1250', -2, '-1300'),
    ('0.06666666666666666667', 2, '0.07'),
    ('123.456', 1, '123.5'),
    ('7', 0, '7'),
]


class RoundTests(TestCase):
    def test_matches_postgresql(self):
        for value, digits, expected in POSTGRES_ROUND:
            with self.subTest(value=value, digits=digits):
                result = orbital_math.orbital_round(Decimal(value), digits)
                self.assertIsInstance(result, Decimal)
                self.assertEqual(str(result), expected)

    def test_differs_from_python_round(self):
        self.assertEqual(round(2.5), 2)
        self.assertEqual(orbital_math.orbital_round(2.5), Decimal('3'))
        self.assertEqual(round(2.675, 2), 2.67)
        self.assertEqual(orbital_math.orbital_round(2.675, 2), Decimal('2.68'))

    def test_input_types(self):
        self.assertEqual(repr(orbital_math.orbital_round(7)), "Decimal('7')")
        self.assertEqual(orbital_math.orbital_round(2.675, 2), Decimal('2.68'))  # float: displayed digits
        self.assertEqual(orbital_math.orbital_round(Decimal('2.675'), 2), Decimal('2.68'))

    def test_special_values(self):
        self.assertTrue(orbital_math.orbital_round(math.nan).is_nan())
        self.assertEqual(orbital_math.orbital_round(math.inf), Decimal('Infinity'))
        self.assertEqual(orbital_math.orbital_round(Decimal('-Infinity'), 2), Decimal('-Infinity'))
        self.assertEqual(orbital_math.orbital_round(Decimal('1E+500'), 2), Decimal('1E+500'))
        self.assertEqual(str(orbital_math.orbital_round(Decimal('1E-900'), 2)), '0.00')
        self.assertFalse(orbital_math.orbital_round(Decimal('-0.4')).is_signed())  # no negative zero

    def test_errors(self):
        for args, exc in [((True,), TypeError), (('1.5',), TypeError), ((None,), TypeError),
                          ((1.5, 2.0), TypeError), ((1.5, True), TypeError),
                          ((1, 1001), ValueError), ((1, -1001), ValueError)]:
            with self.subTest(args=args), self.assertRaises(exc):
                orbital_math.orbital_round(*args)

    def test_from_orbital(self):
        self.assertEqual(evaluate('(round (/ 0.2 3) 2)'), Decimal('0.07'))
        self.assertEqual(evaluate('(round (* quantity price) 2)', quantity=3, price=Decimal('19.99')),
                         Decimal('59.97'))
        self.assertEqual(str(evaluate('(round (* self.total 0.05) 2)', self=Record(total=Decimal('1500.00')))),
                         '75.00')


class PrintTests(TestCase):
    def output(self, source, **names):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            result = evaluate(source, **names)
        return buffer.getvalue(), result

    def test_values_separated_by_spaces(self):
        self.assertEqual(self.output('(print "Total:" 12.50 3)'), ('Total: 12.50 3\n', None))

    def test_orbital_spelling(self):
        self.assertEqual(self.output('(print true false null)')[0], 'true false null\n')
        self.assertEqual(self.output(r"""(print 'it\'s' "x")""")[0], "it's x\n")  # strings print unquoted

    def test_empty_line(self):
        self.assertEqual(self.output('(print)')[0], '\n')

    def test_expressions(self):
        self.assertEqual(self.output('(print (round (/ 0.2 3) 2) (= 1 1))')[0], '0.07 true\n')

    def test_no_named_arguments(self):
        with self.assertRaisesRegex(p.OrbitalCompileError, "builtin 'print' does not accept named arguments"):
            p.compile_expression('(print "x" :end "")')


class DivideTests(TestCase):
    def test_integers_divide_as_decimal(self):
        self.assertEqual(orbital_math.orbital_divide(1, 4), Decimal('0.25'))
        self.assertIsInstance(orbital_math.orbital_divide(10, 2), Decimal)

    def test_other_operands(self):
        self.assertEqual(orbital_math.orbital_divide(Decimal('1'), 4), Decimal('0.25'))
        with self.assertRaises(TypeError):
            orbital_math.orbital_divide(Decimal('1'), 1.5)  # no silent float mixing

    def test_division_by_zero(self):
        with self.assertRaises(ZeroDivisionError):
            orbital_math.orbital_divide(1, 0)


class AggregateTests(TestCase):
    def setUp(self):
        self.lines = [Record(total=Decimal('10.00'), quantity=2, price=Decimal('5.00')),
                      Record(total=Decimal('0'), quantity=1, price=Decimal('7.50')),
                      Record(total=Decimal('4.50'), quantity=3, price=Decimal('1.50'))]

    def test_count(self):
        self.assertEqual(evaluate('(count xs)', xs=[1, None, 3]), 2)
        self.assertEqual(evaluate('(count xs)', xs=[]), 0)
        self.assertEqual(evaluate('(count (collect (l in lines) (when (> l.total 0)) l))', lines=self.lines), 2)

    def test_sum(self):
        self.assertEqual(evaluate('(sum xs)', xs=[1, 2, 3]), 6)
        self.assertIsInstance(evaluate('(sum xs)', xs=[1, 2, 3]), int)
        self.assertEqual(evaluate('(sum xs)', xs=[1, Decimal('2.5'), None]), Decimal('3.5'))
        self.assertEqual(evaluate('(sum xs)', xs=[0.1, 0.2]), Decimal('0.3'))  # floats via displayed digits
        self.assertEqual(evaluate('(sum (collect (l in lines) (* l.quantity l.price)))', lines=self.lines),
                         Decimal('22.00'))

    def test_avg(self):
        self.assertEqual(evaluate('(avg xs)', xs=[1, 2]), Decimal('1.5'))
        self.assertIsInstance(evaluate('(avg xs)', xs=[1, 2]), Decimal)
        self.assertEqual(evaluate('(avg xs)', xs=[1, None, 2]), Decimal('1.5'))  # null left out of the count
        self.assertEqual(evaluate('(round (avg xs) 2)', xs=[1, 2, 2]), Decimal('1.67'))

    def test_max_and_min(self):
        self.assertEqual(evaluate('(max xs)', xs=[3, 9, None, 1]), 9)
        self.assertEqual(evaluate('(min xs)', xs=[3, 9, None, 1]), 1)
        self.assertEqual(evaluate('(max 1 5 3)'), 5)
        self.assertEqual(evaluate('(min 1 5 3)'), 1)
        self.assertEqual(evaluate('(max a null)', a=4), 4)  # like greatest()
        self.assertEqual(evaluate('(max xs)', xs=['b', 'a']), 'b')
        self.assertEqual(evaluate('(max (collect (l in lines) l.total))', lines=self.lines), Decimal('10.00'))

    def test_empty_is_null_like_postgresql(self):
        for name in ('sum', 'avg', 'max', 'min'):
            with self.subTest(name=name):
                self.assertIsNone(evaluate(f'({name} xs)', xs=[]))
                self.assertIsNone(evaluate(f'({name} xs)', xs=[None, None]))
        self.assertIsNone(evaluate('(max null null)'))

    def test_errors(self):
        cases = [('(sum xs)', {'xs': [True]}), ('(sum xs)', {'xs': ['1']}), ('(avg xs)', {'xs': ['1']}),
                 ('(sum "abc")', {}), ('(count 5)', {}), ('(max 5)', {}), ('(max 1 "a")', {})]
        for source, names in cases:
            with self.subTest(source=source), self.assertRaises(TypeError):
                evaluate(source, **names)
