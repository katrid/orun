"""
Tests for the Orbe ORM forms of Orbital (orun/orbital/models.py): model,
extend, field and the join query.

Pure unit tests, like tests.py: no settings, database or app registry needed.

    cd tests && PYTHONPATH=.. python -m unittest test_orbital.test_models
"""
from unittest import TestCase

from orun.orbital import models
from orun.orbital import parser as p

# Model, extend and join examples from docs/orbital/grammar.md (sections 15-16).
GRAMMAR_EXAMPLES = [
    '(model res-partner\n    (let title "Parceiros")\n    (field name: string)\n    (field active: bool true))',
    '''(model sale-order
    (let title "Pedidos de venda")

    (field number: string)
    (field customer: #res-partner)
    (field total: (decimal 15 2) 0)
    (field state: string "draft")

    (@transaction)
    (fn approve ()
        (set self->state "approved"))

    (fn requires-approval (): bool
        (return (> self->total 1000))))''',
    '''(extend #res-partner
    (field credit-limit: decimal 0)

    (fn has-credit (): bool
        (return (> self->credit-limit 0))))''',
    '''(join (as #sale-order o)
    (join (as #res-partner p) on (= o.customer p.id))
    select o.number p.name o.total
    where (> o.total 0)
    order-by o.total desc
    limit 100)''',
]

SALE_ORDER = '''(model sale-order
    (let title "Pedidos de venda")

    (field number: string :required true :label "Number")
    (field customer: #res-partner)
    (field total: (decimal 15 2) 0)
    (field state: string "draft")

    (property is-big: bool
        (get (=> (> self->total 1000))))

    (@transaction)
    (fn approve ()
        (set self->state "approved"))

    (fn requires-approval (): bool
        (return (> self->total 1000))))'''


class ModelTests(TestCase):
    def parse_one(self, source, registry=None):
        program = p.parse(source, registry=registry)
        self.assertEqual(len(program.body), 1)
        return program.body[0]

    def test_installed_by_default_from_its_module(self):
        registry = p.default_registry()
        self.assertIn('orun.orbital.models', registry.extensions)
        self.assertIs(registry.get('model').handler, models.model)
        self.assertEqual(p.DEFAULT_EXTENSIONS, ('orun.orbital.models',))

    def test_parser_core_has_no_orm_knowledge(self):
        for name in ('Field', 'ModelDefinition', 'ModelExtension', 'Query', 'orbe_extension'):
            with self.subTest(name=name):
                self.assertFalse(hasattr(p, name))
        registry = p.core_registry()
        self.assertFalse(registry.has_body('model'))
        self.assertIsInstance(self.parse_one('(model x)', registry), p.Call)

    def test_model_definition(self):
        model = self.parse_one(SALE_ORDER)
        self.assertIsInstance(model, models.ModelDefinition)
        self.assertEqual(model.name, 'sale-order')
        self.assertEqual([f.name for f in model.fields], ['number', 'customer', 'total', 'state'])
        self.assertEqual([m.name for m in model.methods], ['approve', 'requires-approval'])
        self.assertEqual([prop.name for prop in model.properties], ['is-big'])
        self.assertEqual([a.name for a in model.attributes], ['title'])
        self.assertEqual(model.attributes[0].value.value, 'Pedidos de venda')
        self.assertEqual(model.member('approve').decorators[0].name, 'transaction')
        self.assertIsNone(model.member('missing'))

    def test_fields(self):
        model = self.parse_one(SALE_ORDER)
        number, customer, total, state = model.fields
        self.assertEqual(number.type, p.TypeName('string'))
        self.assertIsNone(number.default)
        self.assertEqual(number.option('required').value, True)
        self.assertEqual(number.option('label').value, 'Number')
        self.assertIsNone(number.option('missing'))
        self.assertEqual(customer.type, p.TypeRef(p.Reference('res-partner')))  # relation target
        self.assertEqual(total.type, p.TypeApply('decimal', (p.Literal('integer', '15', '15'),
                                                             p.Literal('integer', '2', '2'))))
        self.assertEqual(total.default, p.Literal('integer', '0', '0'))
        self.assertEqual(state.default.value, 'draft')

    def test_decorated_field(self):
        model = self.parse_one('(model m (@computed) (field total: decimal :store false))')
        self.assertEqual(model.fields[0].decorators[0].name, 'computed')

    def test_model_extension(self):
        ext = self.parse_one('(extend #res-partner\n'
                             '    (field credit-limit: decimal 0)\n'
                             '    (fn has-credit (): bool\n'
                             '        (return (> self->credit-limit 0))))')
        self.assertIsInstance(ext, models.ModelExtension)
        self.assertEqual(ext.reference, p.Reference('res-partner'))
        self.assertEqual([f.name for f in ext.fields], ['credit-limit'])
        self.assertEqual([m.name for m in ext.methods], ['has-credit'])

    def test_empty_model(self):
        self.assertEqual(self.parse_one('(model res-partner)').members, ())

    def test_several_models(self):
        program = p.parse('(model res-partner (field name: string))\n'
                          '(model sale-order (field customer: #res-partner))\n'
                          '(extend #res-partner (field orders: (list #sale-order)))')
        self.assertEqual([type(n).__name__ for n in program.body],
                         ['ModelDefinition', 'ModelDefinition', 'ModelExtension'])

    def test_grammar_examples(self):
        for source in GRAMMAR_EXAMPLES:
            with self.subTest(source=source[:50]):
                self.assertIsInstance(p.parse(source), p.Program)

    def test_grammar_model(self):
        model = self.parse_one(GRAMMAR_EXAMPLES[1])
        self.assertIsInstance(model, models.ModelDefinition)
        self.assertEqual(model.name, 'sale-order')
        kinds = [type(m).__name__ for m in model.members]
        self.assertEqual(kinds, ['Let', 'Field', 'Field', 'Field', 'Field', 'Function', 'Function'])
        total = model.members[3]
        self.assertEqual(total.type, p.TypeApply('decimal', (p.Literal('integer', '15', '15'),
                                                             p.Literal('integer', '2', '2'))))
        self.assertEqual(total.default, p.Literal('integer', '0', '0'))
        self.assertEqual(model.members[5].decorators[0].name, 'transaction')

    def test_field_metadata(self):
        model = self.parse_one('(model m (field customer: #res-partner :required true :label "Customer"))')
        self.assertEqual([kw.name for kw in model.members[0].kwargs], ['required', 'label'])

    def test_grammar_extension(self):
        ext = self.parse_one(GRAMMAR_EXAMPLES[2])
        self.assertEqual(ext.reference, p.Reference('res-partner'))
        self.assertEqual([type(m).__name__ for m in ext.members], ['Field', 'Function'])

    def test_errors(self):
        cases = [
            ('(model)', 'missing model name'),
            ('(model #res-partner)', 'use (extend #res-partner ...)'),
            ('(model "x")', 'expected model name'),
            ('(model true)', 'reserved'),
            ('(@model) (model m)', 'decorators cannot be applied'),  # the former model decorator is gone
            ('(@event) (model m)', 'decorators cannot be applied'),
            ('(model m (field name: string) (field name: int))', "duplicate member 'name' in model 'm'"),
            ('(model m (field state: string) (fn state () 1))', "duplicate member 'state'"),
            ('(extend #m (let a 1) (let a 2))', "duplicate member 'a' in extension of '#m'"),
            ('(model m (field x))', "field 'x' requires a type annotation"),
            ('(model m (field x: int 1 2))', 'single default'),
            ('(model m (field x: int :a 1 :a 2))', "duplicate named argument ':a'"),
            ('(model m (type T))', "'type' is not a valid member of a model body"),
            ('(model m (model n))', "'model' is not a valid member of a model body"),
            ('(model m (if a b))', "'if' is not a valid member of a model body"),
            ('(model m 42)', 'not a valid member of a model body'),
            ('(field x: int)', "'field' is only valid inside a model body"),
            ('(type T (field x: int))', "'field' is not a valid member of a type body"),
            ('(f (model m))', 'only valid as a declaration'),
            ('(extend res-partner)', 'model reference'),
            ('(extend)', 'model reference'),
        ]
        for source, fragment in cases:
            with self.subTest(source=source):
                with self.assertRaises(p.OrbitalSyntaxError) as cm:
                    p.parse(source)
                self.assertIn(fragment, str(cm.exception))

    def test_not_compilable_as_expressions(self):
        for source, fragment in [('(model m)', 'declarations'), ('(extend #m)', 'declarations'),
                                 ('(join #a select x)', 'ORM query compiler')]:
            with self.subTest(source=source):
                with self.assertRaises(p.OrbitalCompileError) as cm:
                    p.compile_expression(source)
                self.assertIn(fragment, str(cm.exception))


class QueryTests(TestCase):
    def parse_one(self, source):
        program = p.parse(source)
        self.assertEqual(len(program.body), 1)
        return program.body[0]

    def test_aliased_source(self):
        q = self.parse_one('(join (as #sale-order o) select o.number)')
        self.assertIsInstance(q, models.Query)
        self.assertEqual(q.source, models.QuerySource(p.Reference('sale-order'), 'o'))

    def test_clauses(self):
        q = self.parse_one('(join (as #sale-order o)\n'
                           '    (join (as #res-partner p) on (= o.customer p.id))\n'
                           '    select o.number p.name\n'
                           '    where (> o.total 0)\n'
                           '    group-by o.number p.name\n'
                           '    having (> (count o.id) 1)\n'
                           '    order-by o.total desc o.number\n'
                           '    limit 100 offset 10)')
        self.assertEqual((q.source.reference.name, q.source.alias), ('sale-order', 'o'))
        self.assertEqual(q.joins[0].source.alias, 'p')
        self.assertEqual(len(q.select), 2)
        self.assertEqual(len(q.group_by), 2)
        self.assertEqual([o.direction for o in q.order_by], ['desc', None])
        self.assertEqual((q.limit.value, q.offset.value), ('100', '10'))

    def test_errors(self):
        cases = [
            ('(join #a where x select y)', "'select' clause"),
            ('(join #a select y limit 1 where x)', 'out of order'),
            ('(join #a select y where a where b)', "duplicate 'where'"),
            ('(join #a select y order-by desc)', 'must follow an ordering'),
            ('(join #a select)', "'select' clause requires at least one expression"),
            ('(join #a select x limit 1 2)', "'limit' clause requires exactly one expression"),
            ('(join (as a b) select x)', 'expected a query source'),
            ('(join #a (join #b x) select y)', 'malformed join clause'),
            ('(join)', 'requires a source model'),
        ]
        for source, fragment in cases:
            with self.subTest(source=source):
                with self.assertRaises(p.OrbitalSyntaxError) as cm:
                    p.parse(source)
                self.assertIn(fragment, str(cm.exception))
