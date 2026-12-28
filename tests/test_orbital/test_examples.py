"""
Runs the example Orbital programs in tests/test_orbital/examples/.

Each ``name.orb`` is imported through the .orb import hook, and what it prints
must equal ``name.out`` exactly. To add an example, drop both files in the
directory.

    cd tests && PYTHONPATH=.. python -m unittest test_orbital.test_examples
"""
import contextlib
import io
import os
import sys
from unittest import TestCase

from orun.orbital import importer

EXAMPLES = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'examples')


def example_names():
    return sorted(name[:-len('.orb')] for name in os.listdir(EXAMPLES) if name.endswith('.orb'))


class ExampleProgramTests(TestCase):
    def setUp(self):
        self.saved_path = list(sys.path)
        self.saved_modules = set(sys.modules)
        sys.path.insert(0, EXAMPLES)
        importer.install()

    def tearDown(self):
        importer.uninstall()
        sys.path[:] = self.saved_path
        for name in set(sys.modules) - self.saved_modules:
            del sys.modules[name]

    def run_example(self, name):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            __import__(name)  # importing an .orb file runs it
        return output.getvalue()

    def test_examples_have_expected_output(self):
        names = example_names()
        self.assertIn('invoice', names)
        for name in names:
            with self.subTest(example=name):
                with open(os.path.join(EXAMPLES, name + '.out'), encoding='utf-8') as f:
                    expected = f.read()
                self.assertEqual(self.run_example(name), expected)

    def test_invoice_values(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            import invoice
        # The program's top-level names are module attributes, with Python names.
        self.assertEqual(str(invoice.total), '932.67')
        self.assertEqual(invoice.keyboard.total, invoice.keyboard.quantity * invoice.keyboard.price)
        self.assertEqual(str(invoice.discount_rate(invoice.subtotal)), '0.10')
        self.assertEqual(invoice.discount_rate(100), 0)
