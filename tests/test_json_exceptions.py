import json
import logging
from unittest import TestCase
from unittest.mock import patch

from orun.core.exceptions import PermissionDenied, SuspiciousOperation
from orun.core.handlers.exception import convert_exception_to_response
from orun.http import Http404, HttpRequest
from orun.utils.log import DebugOrJsonException, log_response


class JsonExceptionTests(TestCase):
    def test_traceback_logged_once(self):
        request = HttpRequest()
        request.content_type = 'application/json'
        request.path = '/api/test'

        def failing_view(request):
            raise error('test failure')

        handler = convert_exception_to_response(failing_view)
        cases = ((SuspiciousOperation, 400), (PermissionDenied, 403), (Http404, 404), (RuntimeError, 500))
        for error, status in cases:
            with self.subTest(status=status), self.assertLogs('orun') as logs:
                response = handler(request)
                self.assertEqual(response.status_code, status)
                # BaseHandler also tries to log responses with status >= 400.
                log_response('duplicate', response=response, request=request)
                self.assertEqual(len(logs.records), 1)
                record = logs.records[0]
                self.assertEqual(record.name, 'orun.contrib.admin')
                self.assertEqual(record.levelno, logging.ERROR if status == 500 else logging.WARNING)
                self.assertIs(record.request, request)
                self.assertEqual(record.status_code, status)
                self.assertIn(request.path, record.getMessage())
                self.assertIs(record.exc_info[0], error)
                self.assertIn('in failing_view', logs.output[0])
                self.assertIn('test failure', json.loads(response.content)['detail'])
                with patch('orun.utils.log.settings.DEBUG', False):
                    self.assertTrue(DebugOrJsonException().filter(record))
