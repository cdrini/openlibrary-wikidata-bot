"""
Helpers for the record_fixtures.py scripts, which re-record the real responses
each job's tests replay. Requests go out one at a time with a pause between
them, so re-recording stays kind to the services.
"""
import json
import time
from pathlib import Path

import requests

OL_BASE_URL = 'https://openlibrary.org'
USER_AGENT = 'openlibrary-wikidata-bot-tests'
PAUSE_SECONDS = 1


def create_session() -> requests.Session:
    """Return a requests session identifying itself as these tests."""
    session = requests.Session()
    session.headers['User-Agent'] = USER_AGENT
    return session


def fetch_ol_json(session: requests.Session, path: str) -> dict:
    """GET an Open Library JSON path, pausing first to stay polite."""
    time.sleep(PAUSE_SECONDS)
    response = session.get(OL_BASE_URL + path, timeout=60)
    response.raise_for_status()
    return response.json()


def write_fixture(fixtures_dir: Path, name: str, data) -> None:
    """Write data as pretty-printed JSON into fixtures_dir."""
    fixtures_dir.mkdir(exist_ok=True)
    path = fixtures_dir / name
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print(f'Wrote {path}')
