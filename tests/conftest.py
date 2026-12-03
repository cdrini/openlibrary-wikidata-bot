"""
Fixtures shared by every job's tests. Each job's own directory under
tests/jobs/ holds its recorded fixtures, fakes, and tests.
"""
import importlib.util
import json
import os
import re
from pathlib import Path

import pytest
import responses

# Must be set before pywikibot is first imported.
os.environ['PYWIKIBOT_NO_USER_CONFIG'] = '1'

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
            spec = importlib.util.spec_from_file_location(name, JOBS_DIR / f'{name}.py')
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
        finally:
            os.chdir(cwd)
        return module

    return _import_job


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    """olclient reads and writes its config under ~, so point ~ somewhere disposable."""
    monkeypatch.setenv('HOME', str(tmp_path))


@pytest.fixture
def ol_responses():
    """{path: json} of recorded Open Library responses; each job's conftest overrides this."""
    raise NotImplementedError('define an ol_responses fixture in the job test directory')


@pytest.fixture
def ol_server(ol_responses):
    """
    Replay ol_responses for GETs and capture PUTs.
    Unrecorded GETs get a 404, which olclient doesn't retry.

    Yields a list that collects each PUT as {'path': ..., 'body': ...}.
    """
    puts = []

    def serve_get(request):
        path = request.url[len(OL_BASE_URL):]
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
