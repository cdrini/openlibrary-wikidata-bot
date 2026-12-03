import importlib.util
import json
import os
import re
from pathlib import Path

import pytest
import responses

# Must be set before pywikibot is first imported.
os.environ['PYWIKIBOT_NO_USER_CONFIG'] = '1'

REPO_DIR = Path(__file__).parent.parent
JOBS_DIR = REPO_DIR / 'openlibrary-wikidata-bot' / 'jobs'
FIXTURES_DIR = Path(__file__).parent / 'fixtures'
OL_BASE_URL = 'https://openlibrary.org'


def load_fixture(name: str):
    """Load a JSON fixture written by record_fixtures.py."""
    return json.loads((FIXTURES_DIR / name).read_text(encoding='utf-8'))


def import_job(tmp_path_factory, name: str):
    """
    Import a job module by file path, since its package dir isn't importable.
    Jobs create log dirs relative to the cwd at import, so import from a tmp dir.
    """
    cwd = os.getcwd()
    os.chdir(tmp_path_factory.mktemp('job_cwd'))
    try:
        spec = importlib.util.spec_from_file_location(name, JOBS_DIR / f'{name}.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        os.chdir(cwd)
    return module


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    """olclient reads and writes its config under ~, so point ~ somewhere disposable."""
    monkeypatch.setenv('HOME', str(tmp_path))


@pytest.fixture
def ol_server():
    """
    Replay recorded Open Library responses for GETs and capture PUTs.
    Unrecorded GETs get a 404, which olclient doesn't retry.

    Yields a list that collects each PUT as {'path': ..., 'body': ...}.
    """
    recorded = load_fixture('openlibrary_responses.json')
    puts = []

    def serve_get(request):
        path = request.url[len(OL_BASE_URL):]
        if path not in recorded:
            return 404, {}, json.dumps({'error': f'no recorded response for {path}'})
        return 200, {}, json.dumps(recorded[path])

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
