"""
Re-record the real Wikidata query rows and Open Library works the tests
replay. Run from the repo root:

    python tests/jobs/sync_work_qids_by_olids/record_fixtures.py
"""
import ast
import sys
import time
from pathlib import Path

# Run directly with python, so tests/ isn't on sys.path.
sys.path.insert(0, str(Path(__file__).parents[2]))
from recording import PAUSE_SECONDS, create_session, fetch_ol_json, write_fixture  # noqa: E402

FIXTURES_DIR = Path(__file__).parent / 'fixtures'
JOB_PATH = Path(__file__).parents[3] / 'openlibrary-wikidata-bot' / 'jobs' / 'sync_work_qids_by_olids' / 'sync_work_qids_by_olids.py'

# Wikidata items, chosen for the situation each one exercises on Open Library.
CASES = {
    'Q1545259': 'the OL work lacks the QID',
    'Q459303': 'the OL work already has the QID',
    'Q486292': 'the OL work has a different QID',
    'Q5256514': 'the OL work redirects to another work lacking the QID',
    'Q11834': 'shares its OL work with Q101084630',
    'Q101084630': 'shares its OL work with Q11834',
    'Q1031337': 'lists two OL works',
}


def read_job_constant(name: str):
    """Return a constant from the job's source, since importing the job creates its log files."""
    for node in ast.parse(JOB_PATH.read_text(encoding='utf-8')).body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], 'id', None) == name:
            return ast.literal_eval(node.value)
    raise SystemExit(f'No {name} in {JOB_PATH}')


def record_wikidata_rows(session) -> list:
    """Return the job's query rows for just the CASES items."""
    values = 'VALUES ?item { %s }\n' % ' '.join(f'wd:{qid}' for qid in CASES)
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
    missing = set(CASES) - {row['item']['value'].rsplit('/', 1)[-1] for row in rows}
    if missing:
        raise SystemExit(f'No query rows for {sorted(missing)}; pick new cases')
    return sorted(rows, key=lambda row: (row['item']['value'], row['olid']['value']))


def record_ol_responses(session, rows: list) -> dict:
    """Return {path: json} for the rows' OL works, and the works they redirect to."""
    responses = {}
    keys = sorted({'/works/' + row['olid']['value'] for row in rows})
    while keys:
        key = keys.pop(0)
        path = f'{key}.json'
        if path in responses:
            continue
        responses[path] = doc = fetch_ol_json(session, path)
        if doc['type']['key'] == '/type/redirect':
            keys.append(doc['location'])
    return responses


if __name__ == '__main__':
    session = create_session()
    rows = record_wikidata_rows(session)
    write_fixture(FIXTURES_DIR, 'wikidata_rows.json', rows)
    write_fixture(FIXTURES_DIR, 'openlibrary_responses.json', record_ol_responses(session, rows))
