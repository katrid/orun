from unittest import TestCase

from orun import api


class SubactionTests(TestCase):
    def test_label_on_descriptor_and_bound_method(self):
        class Example:
            @api.subaction('Encerrar')
            @api.classmethod(alters_data=True)
            def close(cls, pk):
                return pk

            @api.subaction('Consultar')
            @api.method
            def check(self):
                return True

        for attr, label in [('close', 'Encerrar'), ('check', 'Consultar')]:
            descriptor = vars(Example)[attr]
            self.assertEqual(descriptor.__subaction__, label)
            self.assertEqual(getattr(Example, attr).__subaction__, label)
            self.assertTrue(descriptor.exposed)
            self.assertEqual(descriptor.meth_name, attr)
        self.assertTrue(Example.close.alters_data)
        self.assertEqual(Example.close(17), 17)

    def test_bare_decorator_preserves_callable(self):
        def approve():
            return True

        self.assertIs(api.subaction(approve), approve)
        self.assertEqual(approve.__subaction__, 'approve')
