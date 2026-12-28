from unittest import TestCase

from orun.db.utils import ConnectionHandler


class PhysicalTableTests(TestCase):
    def test_stale_snapshot_and_similarly_named_table(self):
        connection = ConnectionHandler({
            'default': {'ENGINE': 'orun.db.backends.sqlite3', 'NAME': ':memory:'}
        })['default']
        with connection.cursor() as cursor:
            self.addCleanup(connection.connection.close)
            cursor.execute('CREATE TABLE orun_metadata (content text)')
            cursor.execute('INSERT INTO orun_metadata VALUES (%s)', ['{"tables":[{"name":"sales_order"}]}'])
            cursor.execute('CREATE TABLE "sales.order" (id integer)')
            exists = connection.introspection.table_exists
            self.assertFalse(exists('"sales_order"'))
            cursor.execute('CREATE TABLE "Sales_Order" (id integer)')
            self.assertTrue(exists('"sales_order"'))
            cursor.execute('DROP TABLE "Sales_Order"')
            self.assertFalse(exists('"sales_order"'))
