import unittest
from uuid import uuid4

from orun.conf import settings
from orun.db import connection
from orun.db.utils import UniqueViolation


@unittest.skipUnless(connection.vendor == 'postgresql', 'PostgreSQL required')
class PostgreSQLBackendTests(unittest.TestCase):
    def test_client_binding_and_types(self):
        key = uuid4()
        with connection.cursor() as cursor:
            cursor.execute('CREATE TEMP TABLE pg_driver_test (id uuid PRIMARY KEY, label text DEFAULT %s)', ["O'Brien"])
            self.addCleanup(self.drop_table)
            cursor.execute('INSERT INTO pg_driver_test (id) VALUES (%s)', [key])
            cursor.execute("SELECT id, label, ARRAY['::1'::inet], now() FROM pg_driver_test")
            row = cursor.fetchone()
            self.assertEqual(row[:3], (key, "O'Brien", ['::1']))
            self.assertEqual(row[3].tzinfo is not None, settings.USE_TZ)
            with self.assertRaises(UniqueViolation) as error:
                cursor.execute('INSERT INTO pg_driver_test (id) VALUES (%s)', [key])
            self.assertEqual(error.exception.constraint_name, 'pg_driver_test_pkey')

    def drop_table(self):
        with connection.cursor() as cursor:
            cursor.execute('DROP TABLE pg_temp.pg_driver_test')

    def test_named_cursor(self):
        with connection.chunked_cursor() as cursor:
            cursor.execute('SELECT %s::integer', [42])
            self.assertEqual(cursor.fetchone(), (42,))

    def test_notices(self):
        with connection.cursor() as cursor:
            cursor.execute("DO $$ BEGIN RAISE NOTICE 'hello'; END $$")
        self.assertEqual(connection.get_notices()[-1].strip(), 'NOTICE:  hello')

    def test_function_call(self):
        with connection.cursor() as cursor:
            cursor.callproc('pg_catalog.lower', ['Hello'])
            self.assertEqual(cursor.fetchone(), ('hello',))

    def test_debug_sql_and_schema_literals(self):
        with connection.cursor() as cursor:
            value = "O'Brien"
            literal = connection.schema_editor().quote_value(value)
            query = connection.ops.last_executed_query(cursor, 'SELECT %s', [value])
            self.assertEqual(query, f'SELECT {literal}')
            cursor.execute(query)
            self.assertEqual(cursor.fetchone(), (value,))

    def test_shell_database(self):
        from unittest.mock import patch

        params = connection.get_connection_params()
        with patch('subprocess.check_call') as run:
            connection.client.runshell_db({'dbname': params['dbname']})
        run.assert_called_once_with(['psql', connection.settings_dict['NAME']])
