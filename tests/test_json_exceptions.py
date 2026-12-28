import json
from contextlib import redirect_stderr
from io import StringIO
from unittest import TestCase

from orun.core.exceptions import PermissionDenied, SuspiciousOperation
from orun.core.handlers.exception import convert_exception_to_response
from orun.http import Http404, HttpRequest


class JsonExceptionTests(TestCase):
    def test_traceback_printed_once_to_stderr(self):
        request = HttpRequest()
        request.content_type = 'application/json'

        def failing_view(request):
            raise error('test failure')

        handler = convert_exception_to_response(failing_view)
        for error, status in ((SuspiciousOperation, 400), (PermissionDenied, 403), (Http404, 404), (RuntimeError, 500)):
            with self.subTest(status=status), redirect_stderr(StringIO()) as console:
                response = handler(request)
                self.assertEqual(response.status_code, status)
                self.assertIn('in failing_view', console.getvalue())
                self.assertIn('test failure', console.getvalue())
                self.assertEqual(console.getvalue(), json.loads(response.content)['detail'])
