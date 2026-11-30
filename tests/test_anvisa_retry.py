import pytest
import requests
from collectors import anvisa


def test_discovery_recovers_from_connection_reset(monkeypatch):
    attempts = []
    class Response:
        status_code = 200
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def raise_for_status(self): pass
        def iter_content(self, size): yield b'<html>ok</html>'
    def request(url, **kwargs):
        attempts.append(url)
        if len(attempts) < 3:
            raise requests.ConnectionError('Connection aborted.', ConnectionResetError(104, 'Connection reset by peer'))
        return Response()
    monkeypatch.setattr(anvisa.requests, 'get', request)
    delays = []
    monkeypatch.setattr(anvisa.time, 'sleep', delays.append)
    assert anvisa.get(anvisa.LANDING) == (b'<html>ok</html>', anvisa.LANDING)
    assert attempts == [anvisa.LANDING] * 3
    assert delays == [1, 2]


def test_exhaustion_retains_failure_without_baseline(tmp_path, monkeypatch):
    attempts = []
    def request(url, **kwargs):
        attempts.append(url)
        raise requests.ConnectionError('reset')
    monkeypatch.setattr(anvisa.requests, 'get', request)
    monkeypatch.setattr(anvisa.time, 'sleep', lambda _: None)
    result = anvisa.collect(tmp_path)
    assert result['status'] == 'error'
    assert 'row' not in result
    assert not (tmp_path / 'state.json').exists()
    assert attempts == [anvisa.LANDING] * 3


@pytest.mark.parametrize('error', [requests.HTTPError('403 Forbidden'), requests.HTTPError('429 Too Many Requests'), requests.exceptions.SSLError('TLS failed'), requests.exceptions.ProxyError('proxy failed')])
def test_access_denials_and_security_errors_are_not_retried(monkeypatch, error):
    attempts = []
    def request(url, **kwargs):
        attempts.append(url)
        raise error
    monkeypatch.setattr(anvisa.requests, 'get', request)
    with pytest.raises(type(error)):
        anvisa.get(anvisa.LANDING)
    assert attempts == [anvisa.LANDING]
