"""
Fixtures shared by every job's tests. Each job's own directory under
tests/jobs/ holds its tests, fakes (conftest.py), and recorded responses
(fixtures/).
"""
import importlib.util
import json
import os
import re
import tempfile
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
import responses

# Must be set before pywikibot is first imported, so it never reads or
# writes the user's real ~/.pywikibot. pywikibot only accepts a PYWIKIBOT_DIR
# containing a user-config.py; with PYWIKIBOT_NO_USER_CONFIG it's never loaded.
os.environ['PYWIKIBOT_NO_USER_CONFIG'] = '1'
os.environ['PYWIKIBOT_DIR'] = tempfile.mkdtemp(prefix='pywikibot-')
Path(os.environ['PYWIKIBOT_DIR'], 'user-config.py').touch()

JOBS_DIR = Path(__file__).parent.parent / 'openlibrary-wikidata-bot' / 'jobs'
OL_BASE_URL = 'https://openlibrary.org'


@pytest.fixture(scope='session')
def import_job(tmp_path_factory):
    """
    Return a function importing a job module by name. Imports go by file path,
    since the jobs' package dir isn't importable, and run from a tmp dir,
    since jobs create their log dirs relative to the cwd at import.
    """
    def _import_job(name: str):
        cwd = os.getcwd()
        os.chdir(tmp_path_factory.mktemp(f'{name}_cwd'))
        try:
            spec = importlib.util.spec_from_file_location(name, JOBS_DIR / name / f'{name}.py')
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        finally:
            os.chdir(cwd)
        return module

    return _import_job


@pytest.fixture(autouse=True)
def isolate_home(tmp_path, monkeypatch):
    """olclient reads and writes its config under ~, so point ~ somewhere disposable."""
    monkeypatch.setenv('HOME', str(tmp_path))


@pytest.fixture
def load_fixture(request):
    """Return a function loading a JSON file from the requesting test's fixtures/ dir."""
    fixtures_dir = request.path.parent / 'fixtures'

    def _load_fixture(name: str):
        return json.loads((fixtures_dir / name).read_text(encoding='utf-8'))

    return _load_fixture


@pytest.fixture
def ol_responses(load_fixture):
    """
    {path: json} of the job's recorded Open Library responses. A fresh copy per
    test, so a test can edit it to build a scenario before running the job.
    """
    return load_fixture('openlibrary_responses.json')


@pytest.fixture
def ol_server(ol_responses):
    """
    Replay ol_responses for GETs and capture PUTs.
    Unrecorded GETs get a 404, which olclient doesn't retry. /api/get_many
    returns whichever of its keys have a recorded {key}.json.

    Yields a list that collects each PUT as {'path': ..., 'body': ...}.
    """
    puts = []

    def serve_get(request):
        path = request.url[len(OL_BASE_URL):]
        if path.startswith('/api/get_many?'):
            keys = json.loads(parse_qs(urlsplit(path).query)['keys'][0])
            result = {key: ol_responses[f'{key}.json'] for key in keys if f'{key}.json' in ol_responses}
            return 200, {}, json.dumps({'status': 'ok', 'result': result})
        if path not in ol_responses:
            return 404, {}, json.dumps({'error': f'no recorded response for {path}'})
        return 200, {}, json.dumps(ol_responses[path])

    def capture_put(request):
        puts.append({
            'path': request.url[len(OL_BASE_URL):],
            'body': json.loads(request.body),
        })
        return 200, {}, '{}'

    url_pattern = re.compile(re.escape(OL_BASE_URL) + '/.*')
    with responses.RequestsMock(assert_all_requests_are_fired=False) as rsps:
        rsps.add_callback(responses.GET, url_pattern, callback=serve_get)
        rsps.add_callback(responses.PUT, url_pattern, callback=capture_put)
        yield puts
