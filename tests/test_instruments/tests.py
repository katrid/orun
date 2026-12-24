from orun.core.exceptions import ValidationError
from orun.test import TestCase

from .models import InstrumentedModel, ChildInstrumentedModel, InstrumentedHelperModel, NewModel


class TestInstruments(TestCase):
    def test_instruments(self):
        self.assertIn('Instrument', InstrumentedModel.__model_instruments__)
        self.assertEqual(InstrumentedModel.Instrument.x, 1)
        self.assertEqual(ChildInstrumentedModel.Instrument.x, 2)
        # class with a contributor descendent must override attributes
        self.assertEqual(InstrumentedHelperModel.Instrument.x, 3)
        self.assertEqual(NewModel.Instrument.x, 3)

    def test_rules(self):
        n = NewModel()
        # value with latest helper/contributor method override
        self.assertEqual(n.calc(), 20)

    def test_required_fields(self):
        record = NewModel(title='   ')
        with self.assertRaises(ValidationError) as caught:
            record.rules.validate(record)
        errors = caught.exception.error_dict
        self.assertEqual(set(errors), {'title', 'quantity'})
        self.assertEqual(errors['title'][0].code, 'blank')
        self.assertEqual(errors['quantity'][0].code, 'null')
        self.assertEqual(record.title, '   ')

    def test_required_fields_accept_zero_and_false(self):
        record = NewModel(title='Item', quantity=0, enabled=False)
        self.assertIsNone(record.rules.validate(record))

    def test_save_rejects_empty_title(self):
        record = NewModel(title='', quantity=0)
        with self.assertRaises(ValidationError):
            record.save()
        self.assertIsNone(record.pk)

    def test_partial_write_checks_only_selected_fields(self):
        record = NewModel(id=1, title='', quantity=0)
        record.rules.validate(record, update_fields={'quantity'})
        with self.assertRaises(ValidationError):
            record.update(title=None)
