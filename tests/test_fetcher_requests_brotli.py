"""Accept-Encoding: br is only dropped when the installed Brotli is
newer than urllib3 can handle."""
import sys
import types
from unittest.mock import patch

from fanficfare.fetchers import fetcher_requests


def fake_modules(new_brotli, new_urllib3):
    class Decompressor:
        pass
    if new_brotli:
        Decompressor.can_accept_more_data = lambda self: True
    brotli = types.SimpleNamespace(Decompressor=Decompressor)

    class BrotliDecoder:
        pass
    if new_urllib3:
        BrotliDecoder.has_unconsumed_tail = property(lambda self: False)
    response = types.SimpleNamespace(BrotliDecoder=BrotliDecoder)
    return {'brotli': brotli, 'urllib3.response': response}


def test_detection_matrix():
    cases = {(True, False): True,   # new Brotli, old urllib3: broken
             (True, True): False,
             (False, False): False,
             (False, True): False}
    for (new_brotli, new_urllib3), broken in cases.items():
        with patch.dict(sys.modules, fake_modules(new_brotli, new_urllib3)):
            assert fetcher_requests.brotli_decoding_broken() is broken


def test_no_brotli_installed():
    with patch.dict(sys.modules, {'brotli': None}):
        assert fetcher_requests.brotli_decoding_broken() is False


def test_request_overrides_accept_encoding():
    fetcher = fetcher_requests.RequestsFetcher(lambda k, d=None: d, lambda k, d=[]: d)
    with patch.object(fetcher_requests, '_brotli_broken', True), \
         patch.object(fetcher, 'get_requests_session') as session:
        session.return_value.request.side_effect = RuntimeError("stop")
        try:
            fetcher.request('GET', 'https://example.com/', headers={'User-Agent': 'x'})
        except Exception:
            pass
        headers = session.return_value.request.call_args.kwargs['headers']
        assert headers == {'User-Agent': 'x', 'Accept-Encoding': 'gzip, deflate'}
