"""
Tests for compiling Orbital programs to Python modules (orun/orbital/compiler.py)
and importing .orb files from Python (orun/orbital/importer.py).

Pure unit tests: no settings or database. Each test writes .orb files to a
temporary directory and restores sys.path, sys.modules and the import hooks.

    cd tests && PYTHONPATH=.. python -m unittest test_orbital.test_importer
"""
import ast
import asyncio
import importlib
import os
import sys
import tempfile
import textwrap
import traceback
from decimal import Decimal
from unittest import TestCase

from orun.orbital import importer
from orun.orbital import parser as p
from orun.orbital.compiler import compile_module
from orun.orbital.runtime import OrbitalObject, namespace


def run_module(source, **names):
    """Compile an Orbital program and execute it; return its namespace."""
    code = compile(compile_module(textwrap.dedent(source), 'test.orb'), 'test.orb', 'exec')
    env = namespace(**names)
    exec(code, env)
    return env


class Record:
    def __init__(self, **fields):
        self.__dict__.update(fields)


# ---------------------------------------------------------------------------
# Module compiler
# ---------------------------------------------------------------------------

class CompileModuleTests(TestCase):
    def test_functions(self):
        env = run_module('''
            (fn calculate-total (quantity: int price: decimal): decimal
                (return (round (* quantity price) 2)))
            (fn discount (total: decimal rate: decimal = 0.10): decimal
                (return (* total rate)))
        ''')
        self.assertEqual(env['calculate_total'](10, Decimal('25.50')), Decimal('255.00'))
        self.assertEqual(env['discount'](Decimal('100')), Decimal('10.00'))  # default parameter

    def test_module_level_statements(self):
        env = run_module('''
            (let tax-rate 0.10)
            (let total 0)
            (set total (+ total 5))
        ''')
        self.assertEqual(env['tax_rate'], Decimal('0.10'))
        self.assertEqual(env['total'], 5)

    def test_control_flow(self):
        env = run_module('''
            (fn classify (total: decimal): string
                (if (> total 1000)
                    (return "approval-required")
                    (return "approved")))
            (fn count-to (n: int): int
                (let i 0)
                (while (< i n)
                    (set i (+ i 1)))
                (return i))
            (fn pairs (xs: list ys: list): list
                (let result 0)
                (for (a in xs) (b in ys)
                    (set result (+ result (* a b))))
                (return result))
            (fn nothing ()
                (if false (return 1)))
        ''')
        self.assertEqual(env['classify'](Decimal('1500')), 'approval-required')
        self.assertEqual(env['classify'](Decimal('10')), 'approved')
        self.assertEqual(env['count_to'](3), 3)
        self.assertEqual(env['pairs']([1, 2], [10, 100]), 1 * 10 + 1 * 100 + 2 * 10 + 2 * 100)
        self.assertIsNone(env['nothing']())

    def test_member_assignment(self):
        env = run_module('(fn approve (order: any) (set order->state "approved"))')
        order = Record(state='draft')
        env['approve'](order)
        self.assertEqual(order.state, 'approved')

    def test_async_function(self):
        async def later(value):
            return value
        env = run_module('''
            (async fn fetch-double (x: int): int
                (return (* (await (later x)) 2)))
        ''', later=later)
        self.assertEqual(asyncio.run(env['fetch_double'](21)), 42)

    def test_decorators(self):
        calls = []

        def transaction(func):
            calls.append(('transaction', func.__name__))
            return func

        def event(name):
            def decorate(func):
                calls.append(('event', name, func.__name__))
                return func
            return decorate

        run_module('''
            (@transaction)
            (fn approve () 1)
            (@event "order-approved")
            (fn confirm () 1)
        ''', transaction=transaction, event=event)
        # (@name) is a bare decorator; (@name args...) calls the decorator factory.
        self.assertEqual(calls, [('transaction', 'approve'), ('event', 'order-approved', 'confirm')])

    def test_type(self):
        env = run_module('''
            (type Money
                (let kind "money")
                (property amount: decimal 0)
                (property currency: string 'BRL')
                (property note: string)
                (property label: string
                    (get (=> (+ self->currency "!")))
                    (set (=> (value: string) (set self->currency value))))
                (fn double ()
                    (set self->amount (* self->amount 2))
                    (return self))
                (static fn zero (): Money
                    (return (Money))))
        ''')
        Money = env['Money']
        self.assertTrue(issubclass(Money, OrbitalObject))
        self.assertEqual(Money.__orbital_properties__, ('amount', 'currency', 'note', 'label'))
        self.assertEqual(Money.kind, 'money')  # let member: class attribute
        money = Money(amount=Decimal('10'))
        self.assertEqual((money.amount, money.currency, money.note), (Decimal('10'), 'BRL', None))
        self.assertEqual(money.label, 'BRL!')  # getter
        money.label = 'USD'  # setter
        self.assertEqual(money.currency, 'USD')
        self.assertIs(money.double(), money)  # method with implicit self
        self.assertEqual(money.amount, Decimal('20'))
        self.assertIsInstance(Money.zero(), Money)  # static method
        self.assertEqual(repr(Money(amount=1)), "Money(amount=1, currency='BRL', note=None)")
        self.assertFalse(any(name.startswith('__orbital_get') for name in vars(Money)))  # accessor helpers removed
        with self.assertRaisesRegex(TypeError, "Money has no property 'nope'"):
            Money(nope=1)

    def test_read_only_computed_property(self):
        env = run_module('''
            (type Line
                (property quantity: int 1)
                (property price: decimal 0)
                (property total: decimal (get (=> (* self->quantity self->price)))))
        ''')
        line = env['Line'](quantity=3, price=Decimal('2.50'))
        self.assertEqual(line.total, Decimal('7.50'))
        with self.assertRaises(AttributeError):
            line.total = 1

    def test_accessor_last_expression_is_the_result(self):
        env = run_module('''
            (type T
                (property x: int 2)
                (property a: int (get (=> (let y (* self->x 10)) (+ y 1))))
                (property b: int (get (=> (if (> self->x 1) "big" "small"))))
                (property c: int (get (=> (if (> self->x 1) (return "early")) "late"))))
        ''')
        t = env['T']()
        self.assertEqual((t.a, t.b, t.c), (21, 'big', 'early'))

    def test_no_python_builtins(self):
        env = run_module('(fn size (xs: list): int (return (len xs)))')
        with self.assertRaises(NameError):
            env['size']([1])

    def test_compiled_source(self):
        code = ast.unparse(compile_module('(fn add (a: int b: int): int (return (+ a b)))'))
        self.assertEqual(code, 'def add(a, b):\n    return a + b')

    def test_source_locations(self):
        tree = compile_module('(let a 1)\n\n(fn f ()\n    (return 2))', 'loc.orb')
        assign, func = tree.body
        self.assertEqual((assign.lineno, func.lineno, func.body[0].lineno), (1, 3, 4))

    def test_errors(self):
        cases = [
            ('(static fn f () 1)', "'static' is only valid for functions inside a type"),
            ('(model m (field x: int))', 'need the ORM compiler'),
            ('(extend #m (field x: int))', 'need the ORM compiler'),
            ('(fn f () (join #a select x))', 'ORM query compiler'),
            ('(fn f () (|> a b))', 'no defined Python translation'),
            ('(let x #res-partner)', 'resolve_reference'),
        ]
        for source, fragment in cases:
            with self.subTest(source=source):
                with self.assertRaises(p.OrbitalCompileError) as cm:
                    compile_module(source)
                self.assertIn(fragment, str(cm.exception))


# ---------------------------------------------------------------------------
# Import hook
# ---------------------------------------------------------------------------

class ImporterTests(TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        self.saved_path = list(sys.path)
        self.saved_modules = set(sys.modules)
        sys.path.insert(0, self.root)
        importer.install()

    def tearDown(self):
        importer.uninstall()
        sys.path[:] = self.saved_path
        for name in set(sys.modules) - self.saved_modules:
            del sys.modules[name]
        self.tmp.cleanup()

    def write(self, relative, source):
        path = os.path.join(self.root, relative)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(textwrap.dedent(source))
        importlib.invalidate_caches()
        return path

    def test_import_module(self):
        path = self.write('orb_sales.orb', '''
            ; sales helpers
            (fn calculate-total (quantity: int price: decimal): decimal
                (return (round (* quantity price) 2)))
        ''')
        import orb_sales
        self.assertEqual(orb_sales.calculate_total(10, Decimal('25.50')), Decimal('255.00'))
        self.assertEqual(orb_sales.__file__, path)
        self.assertIsInstance(orb_sales.__loader__, importer.OrbitalLoader)
        self.assertEqual(orb_sales.__spec__.origin, path)

    def test_from_import(self):
        self.write('orb_names.orb', '(let answer 42)\n(fn twice (x: int): int (return (* x 2)))')
        from orb_names import answer, twice
        self.assertEqual((answer, twice(4)), (42, 8))

    def test_module_inside_python_package(self):
        self.write('orb_shop/__init__.py', '')
        self.write('orb_shop/orders.orb', '''
            (fn lines-total (lines: list): decimal
                (return (sum (collect (l in lines) (* l->quantity l->price)))))
        ''')
        from orb_shop import orders
        lines = [Record(quantity=2, price=Decimal('5.00')), Record(quantity=1, price=Decimal('1.50'))]
        self.assertEqual(orders.lines_total(lines), Decimal('11.50'))
        self.assertEqual(orders.__name__, 'orb_shop.orders')

    def test_orbital_package(self):
        self.write('orb_pkg/__init__.orb', '(let version "1.0")')
        self.write('orb_pkg/util.orb', '(fn one (): int (return 1))')
        import orb_pkg
        import orb_pkg.util
        self.assertEqual(orb_pkg.version, '1.0')
        self.assertEqual(orb_pkg.util.one(), 1)
        self.assertTrue(orb_pkg.__loader__.is_package('orb_pkg'))

    def test_python_file_wins_in_same_directory(self):
        self.write('orb_both.py', 'SOURCE = "python"\n')
        self.write('orb_both.orb', '(let source "orbital")')
        import orb_both
        self.assertEqual(orb_both.SOURCE, 'python')

    def test_sys_path_order_is_respected(self):
        first = os.path.join(self.root, 'first')
        second = os.path.join(self.root, 'second')
        self.write('first/orb_order.orb', '(let where "first")')
        self.write('second/orb_order.py', 'where = "second"\n')
        sys.path[0:0] = [first, second]
        import orb_order
        self.assertEqual(orb_order.where, 'first')

    def test_orbital_types_are_python_classes(self):
        self.write('orb_money.orb', '''
            (type Money
                (property amount: decimal 0)
                (property currency: string "BRL"))
        ''')
        from orb_money import Money
        self.assertEqual(repr(Money(amount=Decimal('5'))), "Money(amount=Decimal('5'), currency='BRL')")
        self.assertEqual(Money.__module__, 'orb_money')

    def test_syntax_error_names_the_file(self):
        path = self.write('orb_broken.orb', '(fn f (a) 1)')
        with self.assertRaises(p.OrbitalSyntaxError) as cm:
            import orb_broken  # noqa: F401
        self.assertTrue(str(cm.exception).startswith(f'{path}:1:'))
        self.assertNotIn('orb_broken', sys.modules)

    def test_traceback_shows_orbital_source(self):
        path = self.write('orb_fail.orb', '(fn boom ()\n    (return (missing-name)))')
        import orb_fail
        try:
            orb_fail.boom()
        except NameError:
            frames = traceback.extract_tb(sys.exc_info()[2])
        frame = next(f for f in frames if f.filename == path)
        self.assertEqual(frame.lineno, 2)
        self.assertEqual(frame.line, '(return (missing-name)))')

    def test_runtime_namespace(self):
        self.write('orb_rt.orb', '(fn size (xs: list): int (return (len xs)))\n(fn r (): decimal (return (round 2.5)))')
        import orb_rt
        self.assertEqual(orb_rt.r(), Decimal('3'))  # Orbital builtins are available
        with self.assertRaises(NameError):
            orb_rt.size([1])  # Python builtins are not

    def test_reload(self):
        self.write('orb_reload.orb', '(let value 1)')
        import orb_reload
        self.write('orb_reload.orb', '(let value 2)')
        os.utime(os.path.join(self.root, 'orb_reload.orb'))
        importlib.reload(orb_reload)
        self.assertEqual(orb_reload.value, 2)

    def test_install_and_uninstall(self):
        self.write('orb_toggle.orb', '(let value 1)')
        importer.install()  # idempotent
        self.assertEqual(sum(hook is importer._hook for hook in sys.path_hooks), 1)
        importer.uninstall()
        self.assertFalse(importer.is_installed())
        with self.assertRaises(ImportError):
            import orb_toggle  # noqa: F401
        importer.install()
        import orb_toggle
        self.assertEqual(orb_toggle.value, 1)

    def test_python_imports_unaffected(self):
        import json
        self.assertTrue(hasattr(json, 'loads'))
