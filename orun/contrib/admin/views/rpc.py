from functools import wraps
import logging
from orun.core.exceptions import ValidationError, RPCError, ObjectDoesNotExist
from orun.db.utils import DatabaseError
from orun.http.response import HttpResponseBase
from orun.db import transaction, connection
import orun.messages

logger = logging.getLogger('orun.contrib.admin')


def jsonrpc(fn):
    @wraps(fn)
    def wrapped(request, *args, **kwargs):
        from orun.http import JsonResponse
        data = request.json
        kwargs['params'] = data.get('params')
        res: dict = {
            'jsonrpc': '2.0',
            'id': data.get('id'),
        }
        try:
            with transaction.atomic():
                try:
                    r = fn(request, *args, **kwargs)
                    if isinstance(r, HttpResponseBase):
                        return r

                    res['result'] = r
                finally:
                    if msgs := orun.messages.get():
                        # add katrid.admin.processMessages Response Processor (should be evaluated by client-side)
                        res['katrid.admin.ResponseMessagesProcessor'] = msgs
                    # extract notices from the connection
                    if notices := connection.get_notices():
                        res['notices'] = [
                            {'type': t.lower(), 'message': s.strip()}
                            for t, s in [n.split(':', 1) for n in notices]
                        ]
        except Exception as e:
            service = kwargs.get('service', args[0] if args else None)
            method = data.get('method', kwargs.get('meth', args[1] if len(args) > 1 else None))
            logger.exception('RPC %s.%s failed (%s): %s', service, method, type(e).__name__, e)
            if isinstance(e, ValidationError):
                res['error'] = {
                    'code': getattr(e, 'code', None),
                    'messages': getattr(e, 'error_dict', list(e)),
                }
            elif isinstance(e, DatabaseError):
                res['error'] = {'messages': [str(e)]}
            elif isinstance(e, RPCError):
                res['error'] = {'code': e.code, 'messages': [str(e)]}
            else:
                res['error'] = {'message': str(e)}
        return JsonResponse(res)

    return wrapped
