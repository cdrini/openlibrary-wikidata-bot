"""
Re-record the real Wikidata/Open Library responses the tests replay.

Fetches sequentially with a pause between requests, so it's kind to both
services. Run from the repo root:

    PYWIKIBOT_NO_USER_CONFIG=1 python tests/jobs/sync_edition_olids_by_isbns/record_fixtures.py
"""
import json
import time
from pathlib import Path

import requests
from pywikibot.data.sparql import SparqlQuery

FIXTURES_DIR = Path(__file__).parent / 'fixtures'
OL_BASE_URL = 'https://openlibrary.org'
USER_AGENT = 'openlibrary-wikidata-bot-tests'
PAUSE_SECONDS = 1

# Wikidata edition items, chosen for the situation each one exercises.
CASES = {
    'Q139723109': 'one ISBN-13 matching one OL edition',
    'Q136774225': 'ISBN-10 and ISBN-13 matching the same OL edition',
    'Q107426614': 'two ISBN-13s, only one of which is on OL',
    'Q135406912': 'ISBN-10 ending in X',
    'Q100975419': 'ISBN-10 and ISBN-13, neither on OL',
    'Q100951991': 'OL edition already lists this QID',
}

# Same shape as the job's QUERY, but pinned to CASES. No MINUS on P648, so the
# fixtures stay recordable after the bot (or anyone) links these items.
SPARQL = """
SELECT ?item ?isbn
WHERE {
  VALUES ?item { %s }
  ?item wdt:P31 wd:Q3331189;
        wdt:P212|wdt:P957 ?isbn.
}
ORDER BY ?item ?isbn
"""


def record_sparql_rows() -> list:
    """Return the job's SparqlQuery.select() rows for CASES."""
    query = SPARQL % ' '.join(f'wd:{qid}' for qid in CASES)
    wdqs = SparqlQuery(
        endpoint='https://query.wikidata.org/sparql',
        entity_url='http://www.wikidata.org/entity/',
    )
    return wdqs.select(query)


def fetch_ol_json(session: requests.Session, path: str) -> dict:
    """GET an Open Library JSON path, pausing first to stay polite."""
    time.sleep(PAUSE_SECONDS)
    response = session.get(OL_BASE_URL + path, timeout=60)
    response.raise_for_status()
    return response.json()


def record_ol_responses(isbns: list) -> dict:
    """
    Return {path: json} for every OL request the job makes for these ISBNs:
    the books API lookup, then the edition and each of its authors.

    :param isbns: normalized ISBNs, as the job passes them to olclient
    """
    session = requests.Session()
    session.headers['User-Agent'] = USER_AGENT
    responses = {}
    for isbn in isbns:
        path = f'/api/books.json?bibkeys=ISBN:{isbn}'
        responses[path] = fetch_ol_json(session, path)
        match = responses[path].get(f'ISBN:{isbn}')
        if not match:
            continue
        olid = match['info_url'].split('/books/')[1].split('/')[0]
        edition_path = f'/books/{olid}.json'
        if edition_path in responses:
            continue
        responses[edition_path] = fetch_ol_json(session, edition_path)
        for author in responses[edition_path].get('authors', []):
            author_path = author['key'] + '.json'
            if author_path not in responses:
                responses[author_path] = fetch_ol_json(session, author_path)
    return responses


def write_fixture(name: str, data) -> None:
    """Write data as pretty-printed JSON into the fixtures dir."""
    path = FIXTURES_DIR / name
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print(f'Wrote {path}')


def main():
    FIXTURES_DIR.mkdir(exist_ok=True)
    rows = record_sparql_rows()
    missing = set(CASES) - {row['item'].split('/')[-1] for row in rows}
    if missing:
        raise SystemExit(f'Wikidata returned no ISBNs for {sorted(missing)}; pick new cases')
    write_fixture('wikidata_sparql_rows.json', rows)

    isbns = sorted({row['isbn'].replace('-', '').upper() for row in rows})
    write_fixture('openlibrary_responses.json', record_ol_responses(isbns))


if __name__ == '__main__':
    main()
