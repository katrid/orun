from psycopg import ClientCursor, sql
from psycopg.types.datetime import TimestamptzLoader


class NaiveTimestamptzLoader(TimestamptzLoader):
    """Keep local wall time when USE_TZ is disabled."""

    def load(self, data):
        return super().load(data).replace(tzinfo=None)


class Cursor(ClientCursor):
    def callproc(self, procname, params=None):
        """Preserve the DB-API callproc interface for PostgreSQL functions."""
        args = params if params is not None else ()
        statement = sql.SQL('SELECT * FROM {}({})').format(
            sql.Identifier(*procname.split('.')),
            sql.SQL(', ').join(sql.Placeholder() for _ in args),
        )
        self.execute(statement, args)
        return args
