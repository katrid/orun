import importlib.util
import sqlite3
import unittest

from orun.db import connection, metadata
from orun.db.backends.base.schema import BaseDatabaseSchemaEditor
from orun.db.backends.sqlite3.schema import DatabaseSchemaEditor as SQLiteSchemaEditor
from orun.test import SimpleTestCase


def fk(deferrable):
    # same shape as the constraint ForeignKey.contribute_to_table creates
    return metadata.Constraint(
        name='fk_ir_object__model_id', type='FOREIGN KEY', deferrable=deferrable,
        expressions=['model_id'], references=[[None, 'content_type'], ['id']],
    )


def unique(deferrable):
    return metadata.Constraint(name='uq_ir_object__id', type='UNIQUE', deferrable=deferrable, expressions=['id'])


class TestConstraintDeferral(SimpleTestCase):
    def test_constraint_deferral(self):
        deferral = BaseDatabaseSchemaEditor.constraint_deferral
        self.assertEqual(deferral(fk('DEFERRED')), 'DEFERRED')
        self.assertEqual(deferral(fk('immediate')), 'IMMEDIATE')
        self.assertEqual(deferral(fk(True)), 'DEFERRED')
        for value in (None, False, 'NOT VALID'):
            self.assertIsNone(deferral(fk(value)), value)


class TestBaseConstraintSql(SimpleTestCase):
    def setUp(self):
        self.editor = BaseDatabaseSchemaEditor(connection)

    def test_not_valid_is_omitted(self):
        sql = self.editor.constraint_sql(fk('NOT VALID'))
        self.assertNotIn('NOT VALID', sql)
        self.assertNotIn('DEFERRABLE', sql)

    def test_bool_deferrable(self):
        self.assertNotIn('DEFERRABLE', self.editor.constraint_sql(unique(False)))
        self.assertTrue(self.editor.constraint_sql(unique(True)).endswith(' DEFERRABLE INITIALLY DEFERRED'))

    def test_deferral_mode(self):
        self.assertTrue(self.editor.constraint_sql(fk('IMMEDIATE')).endswith(' DEFERRABLE INITIALLY IMMEDIATE'))


class TestSQLiteConstraintSql(SimpleTestCase):
    def setUp(self):
        self.editor = SQLiteSchemaEditor(connection)

    def create_table(self, *constraints):
        # validate the generated DDL against a scratch SQLite database
        cols = '"id" integer NOT NULL PRIMARY KEY, "model_id" integer NOT NULL'
        sql = ', '.join([cols, *(self.editor.constraint_sql(c) for c in constraints)])
        db = sqlite3.connect(':memory:')
        try:
            db.execute('CREATE TABLE "content_type" ("id" integer NOT NULL PRIMARY KEY)')
            db.execute(f'CREATE TABLE "ir_object" ({sql})')
        finally:
            db.close()
        return sql

    def test_ir_object_constraints(self):
        # regression: used to emit "DEFERRABLE INITIALLY NOT VALID"
        sql = self.create_table(fk('NOT VALID'), unique(None))
        self.assertNotIn('NOT VALID', sql)

    def test_deferrable_fk(self):
        sql = self.create_table(fk('DEFERRED'))
        self.assertIn('DEFERRABLE INITIALLY DEFERRED', sql)

    def test_deferrable_unique_is_omitted(self):
        sql = self.create_table(unique(True))
        self.assertNotIn('DEFERRABLE', sql)


@unittest.skipUnless(importlib.util.find_spec('psycopg2'), 'psycopg2 is not installed')
class TestPostgreSQLConstraintSql(SimpleTestCase):
    def setUp(self):
        from orun.db.backends.postgresql.schema import DatabaseSchemaEditor
        self.editor = DatabaseSchemaEditor(connection)

    def test_not_valid(self):
        self.assertEqual(self.editor.constraint_deferrable_sql(fk('NOT VALID')), ' NOT VALID')
        self.assertEqual(self.editor.constraint_deferrable_sql(fk(None)), ' NOT VALID')
        self.assertEqual(self.editor.constraint_deferrable_sql(unique(None)), '')

    def test_deferral_mode(self):
        self.assertEqual(self.editor.constraint_deferrable_sql(fk('DEFERRED')), ' DEFERRABLE INITIALLY DEFERRED')
        self.assertEqual(self.editor.constraint_deferrable_sql(unique(True)), ' DEFERRABLE INITIALLY DEFERRED')
