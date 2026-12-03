"""
Re-record the real Wikidata dump rows and Open Library authors the tests replay.

Streams the dump the Jenkinsfile feeds the job and stops as soon as every case
has been seen, so only its first few thousand rows are downloaded. Run from the
repo root:

    python tests/jobs/sync_author_identifiers_from_wikidata/record_fixtures.py
"""
import ast
import csv
import gzip
import io
import json
import re
import sys
from pathlib import Path

# Run directly with python, so tests/ isn't on sys.path.
sys.path.insert(0, str(Path(__file__).parents[2]))
from recording import create_session, fetch_ol_json, write_fixture  # noqa: E402

FIXTURES_DIR = Path(__file__).parent / 'fixtures'
JOB_PATH = Path(__file__).parents[3] / 'openlibrary-wikidata-bot' / 'jobs' / 'sync_author_identifiers_from_wikidata' / 'sync_author_identifiers_from_wikidata.py'
DUMP_URL = 'https://openlibrary.org/data/ol_dump_wikidata_latest.txt.gz'
# The cases sat within the first 5000 rows of the 2026-11-30 dump.
MAX_DUMP_ROWS = 20000

# Wikidata items, chosen for the situation each one exercises on Open Library.
CASES = {
    'Q30174484': 'OL author has the QID; Wikidata adds a VIAF ID',
    'Q1342895': 'OL author lacks the QID; Wikidata adds an IMDb ID',
    'Q2773193': 'OL author already has every ID Wikidata has',
    'Q103405041': 'OL author lists a different QID',
    'Q17380372': 'VIAF IDs differ between OL and Wikidata; Wikidata adds an LC NAF ID',
    'Q25675725': 'several VIAF IDs on Wikidata',
    'Q48977835': 'two P648s, both real OL authors',
    'Q5243006': 'two P648s, one redirecting to the other',
    'Q16037615': 'three P648s: an author, a redirect to it, and a redirect to that redirect',
    'Q6139777': 'one P648, a redirect to another author',
    'Q120804904': 'no P648',
}


def read_job_pids() -> set:
    """
    Return the Wikidata properties the job reads: P648 and the keys of its
    WD_PID_TO_OL_IDENTIFIER_NAME. Parsed from source, since importing the job
    creates its log files.
    """
    for node in ast.parse(JOB_PATH.read_text(encoding='utf-8')).body:
        if isinstance(node, ast.Assign) and getattr(node.targets[0], 'id', None) == 'WD_PID_TO_OL_IDENTIFIER_NAME':
            return {'P648', *ast.literal_eval(node.value)}
    raise SystemExit(f'No WD_PID_TO_OL_IDENTIFIER_NAME in {JOB_PATH}')


def trim_item(item: dict, pids: set) -> dict:
    """Keep just what the job reads of a dump item: its id and the statements for pids."""
    return {
        'id': item['id'],
        'statements': {p: v for p, v in item['statements'].items() if p in pids},
    }


def record_dump_rows(session) -> dict:
    """Return {qid: {'item': ..., 'updated': ...}} for CASES, from the start of the dump."""
    csv.field_size_limit(sys.maxsize)
    pids = read_job_pids()
    rows = {}
    with session.get(DUMP_URL, stream=True, timeout=60) as response:
        response.raise_for_status()
        lines = io.TextIOWrapper(gzip.GzipFile(fileobj=response.raw), encoding='utf-8')
        for i, (qid, item_json, updated) in enumerate(csv.reader(lines, delimiter='\t')):
            if qid in CASES:
                rows[qid] = {
                    'item': trim_item(json.loads(item_json), pids),
                    'updated': updated,
                }
            if len(rows) == len(CASES) or i >= MAX_DUMP_ROWS:
                break
    missing = set(CASES) - set(rows)
    if missing:
        raise SystemExit(f'{sorted(missing)} not in the first {MAX_DUMP_ROWS} dump rows; pick new cases')
    return {qid: rows[qid] for qid in CASES}


def record_ol_responses(session, rows: dict) -> dict:
    """
    Return {path: json} for every OL author the job fetches for these rows:
    each valid P648, then each redirect target in turn.
    """
    responses = {}
    for row in rows.values():
        olids = [
            s['value']['content']
            for s in row['item']['statements'].get('P648', [])
            if re.fullmatch(r'OL\d+A', s.get('value', {}).get('content', ''))
        ]
        while olids:
            path = f'/authors/{olids.pop()}.json'
            if path in responses:
                continue
            responses[path] = fetch_ol_json(session, path)
            location = responses[path].get('location', '')
            if responses[path]['type']['key'] == '/type/redirect' and location.startswith('/authors/'):
                olids.append(location.split('/')[-1])
    return responses


def main():
    session = create_session()
    rows = record_dump_rows(session)
    write_fixture(FIXTURES_DIR, 'wikidata_dump_rows.json', rows)
    write_fixture(FIXTURES_DIR, 'openlibrary_responses.json', record_ol_responses(session, rows))


if __name__ == '__main__':
    main()
