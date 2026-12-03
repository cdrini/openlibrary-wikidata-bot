"""
Re-record the real Wikidata query rows and Open Library editions and works the
tests replay. Run from the repo root:

    python tests/jobs/sync_work_qids_by_editions/record_fixtures.py
"""
import ast
import sys
import time
from pathlib import Path

# Run directly with python, so tests/ isn't on sys.path.
sys.path.insert(0, str(Path(__file__).parents[2]))
from recording import PAUSE_SECONDS, create_session, fetch_ol_json, write_fixture  # noqa: E402

FIXTURES_DIR = Path(__file__).parent / 'fixtures'
JOB_PATH = Path(__file__).parents[3] / 'openlibrary-wikidata-bot' / 'jobs' / 'sync_work_qids_by_editions' / 'sync_work_qids_by_editions.py'

# Wikidata edition items, chosen for the situation each one exercises on Open Library.
CASES = {
    'Q116200196': "New Moon: the OL edition's work lacks the QID",
    'Q138649495': "On the Road: the OL edition's work already has the QID",
    'Q116194225': 'The War of the Worlds: one of two Wikidata editions whose OL editions share a work lacking the QID',
    'Q116195223': 'The War of the Worlds: the other of those two',
    'Q100710623': 'an edition of two Wikidata works',
    'Q126552391': 'the OL edition has no work',
    'Q135404504': 'the OL edition is deleted',
}


def read_job_constant(name: str):
    """Return a constant from the job's source, since importing the job creates its log files."""
    for node in ast.parse(JOB_PATH.read_text(encoding='utf-8')).body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], 'id', None) == name:
            return ast.literal_eval(node.value)
    raise SystemExit(f'No {name} in {JOB_PATH}')


def record_wikidata_rows(session) -> list:
    """Return the job's query rows for just the CASES editions."""
    values = 'VALUES ?edition { %s }\n' % ' '.join(f'wd:{qid}' for qid in CASES)
    query = read_job_constant('QUERY').replace('WHERE {\n', 'WHERE {\n  ' + values, 1)
    time.sleep(PAUSE_SECONDS)
    response = session.post(
        read_job_constant('WDQS_ENDPOINT'),
        data={'query': query},
        headers={'Accept': 'application/sparql-results+json'},
        timeout=120,
    )
    response.raise_for_status()
    rows = response.json()['results']['bindings']
    missing = set(CASES) - {row['edition']['value'].rsplit('/', 1)[-1] for row in rows}
    if missing:
        raise SystemExit(f'No query rows for {sorted(missing)}; pick new cases')
    return sorted(rows, key=lambda row: (row['edition']['value'], row['olid']['value'], row['work']['value']))


def record_ol_responses(session, rows: list) -> dict:
    """Return {path: json} for the rows' OL editions and those editions' works."""
    responses = {}
    for olid in sorted({row['olid']['value'] for row in rows}):
        path = f'/books/{olid}.json'
        responses[path] = fetch_ol_json(session, path)
    work_keys = {w['key'] for edition in list(responses.values()) for w in edition.get('works', [])}
    for key in sorted(work_keys):
        responses[f'{key}.json'] = fetch_ol_json(session, f'{key}.json')
    return responses


if __name__ == '__main__':
    session = create_session()
    rows = record_wikidata_rows(session)
    write_fixture(FIXTURES_DIR, 'wikidata_rows.json', rows)
    write_fixture(FIXTURES_DIR, 'openlibrary_responses.json', record_ol_responses(session, rows))
