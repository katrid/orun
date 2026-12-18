from orun.apps import apps
from orun.core.management.base import BaseCommand, CommandError
from orun.db import DEFAULT_DB_ALIAS, connections, router


class Command(BaseCommand):
    help = 'Create the database table for a registered model if it is missing.'

    def add_arguments(self, parser):
        parser.add_argument('model_name', help='Registered model name, such as res.partner.')
        parser.add_argument('--database', default=DEFAULT_DB_ALIAS, help='Database alias to use.')

    def handle(self, model_name, **options):
        try:
            model = apps.get_model(model_name)
        except LookupError as exc:
            raise CommandError(f'Unknown model {model_name!r}.') from exc

        alias = options['database']
        connection = connections[alias]
        meta = model._meta
        if not meta.can_migrate(connection) or not router.allow_migrate_model(alias, model):
            raise CommandError(f'Model {model_name!r} cannot be created on database {alias!r}.')

        connection.prepare_database()
        if connection.introspection.table_exists(meta.db_table):
            if options['verbosity']:
                self.stdout.write(f'Table {meta.db_table} already exists.')
            return

        with connection.schema_editor() as editor:
            table = meta.get_metadata(editor)
            editor.create_table(table)
            for index in table.indexes.values():
                editor.create_index(table, index)
            if not editor._create_table_with_constraints:
                for constraint in table.constraints.values():
                    editor.create_constraint(table, constraint)

        if options['verbosity']:
            self.stdout.write(f'Created table {meta.db_table}.')
