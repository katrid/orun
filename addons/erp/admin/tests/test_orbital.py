from unittest import TestCase

from orun.orbital import parser as p
from orun.orbital.compiler import compile_module


class MenuItemTests(TestCase):
    def setUp(self):
        self.registry = p.default_registry(['erp.admin'])

    def test_package_entry_point(self):
        from erp.admin import extension

        self.assertIn('erp.admin', self.registry.extensions)
        self.assertEqual(self.registry.get('menuitem').owner, 'erp.admin')
        self.assertIs(p.load_extension('erp.admin.orbital'), extension)
        self.registry.install('erp.admin.orbital')

    def parse_item(self, source):
        return p.parse(source, 'menus.orb', registry=self.registry).body[0]

    def test_opt_in_declaration(self):
        from erp.admin.orbital import MenuItem

        source = '(menuitem sales "Sales")'
        self.assertIsInstance(p.parse(source).body[0], p.Call)
        self.assertIsInstance(self.parse_item(source), MenuItem)
        with self.assertRaisesRegex(p.OrbitalSyntaxError, 'only valid as a declaration'):
            self.parse_item(f'(print {source})')
        with self.assertRaisesRegex(p.OrbitalCompileError, 'declarations'):
            p.compile_expression(self.parse_item(source))
        with self.assertRaisesRegex(p.OrbitalCompileError, 'menuitem'):
            compile_module(source, registry=self.registry)

    def test_nested_menu(self):
        root = self.parse_item("""(menuitem contacts "Contacts" :sequence 91 :icon "/contacts.svg"
            (menuitem partners (translate "Partners")
                (menuitem partner "Contacts" :action #view-partner))
            (menuitem countries :action #view-countries))""")
        self.assertEqual(root.id, 'contacts')
        self.assertEqual(root.label.value, 'Contacts')
        self.assertEqual(root.option('sequence').value, '91')
        self.assertEqual(root.option('icon').value, '/contacts.svg')
        partners, countries = root.children
        self.assertEqual(partners.id, 'partners')
        self.assertIsInstance(partners.label, p.Call)
        (partner,) = partners.children
        self.assertEqual(partner.option('action'), p.Reference('view-partner'))
        self.assertEqual(partner.span.start.line, 3)
        self.assertIsNone(countries.label)
        self.assertEqual(countries.option('action'), p.Reference('view-countries'))

    def test_fixture_ids_and_explicit_parent(self):
        item = self.parse_item("""(menuitem "menu.contacts.partners.partner" :name "Contacts"
            :parent "menu.contacts.partners" :action "action.contacts.view.partner")""")
        self.assertEqual(item.id, 'menu.contacts.partners.partner')
        self.assertEqual(item.label.value, 'Contacts')
        self.assertEqual(item.option('parent').value, 'menu.contacts.partners')
        self.assertEqual(item.option('action').value, 'action.contacts.view.partner')

    def test_another_extension_can_add_members(self):
        extra = p.Extension('test.menus', requires=['erp.admin'])
        extra.allow('menuitem', 'let')
        self.registry.install(extra)
        item = self.parse_item("""(menuitem sales "Sales" :icon (asset "sales.svg")
            (let visible true)
            (menuitem orders :action #orders))""")
        self.assertIsInstance(item.option('icon'), p.Call)
        self.assertIsInstance(item.members[0], p.Let)
        self.assertEqual(item.children, (item.members[1],))

    def test_malformed_menu(self):
        for source, error in [
            ('(menuitem)', 'missing menuitem id'),
            ('(menuitem #sales "Sales")', 'expected menuitem id'),
            ('(menuitem "" "Sales")', 'empty menuitem id'),
            ('(menuitem sales)', 'label or :action'),
            ('(menuitem sales "Sales" :name "Orders")', 'label'),
            ('(menuitem sales :action 42)', 'reference'),
            ('(menuitem sales "Sales" :parent "")', 'reference'),
            ('(menuitem sales "Sales" :sequence)', 'has no value'),
            ('(menuitem sales "Sales" :sequence 1 :sequence 2)', 'duplicate named argument'),
            ('(menuitem sales "Sales" (field x: int))', 'not a valid member'),
        ]:
            with self.subTest(source=source), self.assertRaisesRegex(p.OrbitalSyntaxError, error) as exc:
                self.parse_item(source)
            self.assertEqual(exc.exception.span.filename, 'menus.orb')
