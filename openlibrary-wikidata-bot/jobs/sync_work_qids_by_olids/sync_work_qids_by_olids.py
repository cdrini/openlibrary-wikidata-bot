"""
Find Wikidata items with an Open Library work ID and add their QID to that
Open Library work.
"""
import argparse
import csv
import datetime
import json
import logging
from collections import defaultdict
from os import makedirs
from urllib.parse import urlencode

import requests
from olclient import OpenLibrary

WDQS_ENDPOINT = 'https://query-next.wikidata.org/sparql'
# WDQS asks clients to identify themselves and how to reach their maintainers
USER_AGENT = 'openlibrary-wikidata-bot (https://github.com/cdrini/openlibrary-wikidata-bot)'
QUERY = """
SELECT ?item ?olid WHERE {
  ?item wdt:P648 ?olid.  # Open Library ID
  FILTER(REGEX(?olid, "^OL[1-9][0-9]*W$"))
}
"""
# Keys per /api/get_many request; keeps the request URL a sensible length
GET_MANY_BATCH_SIZE = 100
SAVE_COMMENT = '[sync_work_qids_by_olids] add wikidata identifier'

# Setup logger
logger = logging.getLogger("jobs.sync_work_qids_by_olids")
logger.setLevel(logging.DEBUG)
# The logging format
log_formatter = logging.Formatter('%(name)s;%(levelname)-8s;%(asctime)s %(message)s')
# Log warnings+ to console
console_handler = logging.StreamHandler()
console_handler.setLevel(logging.WARN)
console_handler.setFormatter(log_formatter)
logger.addHandler(console_handler)
# Log INFO+ to the log file
log_dir = 'logs/jobs/sync_work_qids_by_olids'
makedirs(log_dir, exist_ok=True)
log_file_datetime = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
log_file = log_dir + '/sync_work_qids_by_olids_%s.log' % log_file_datetime
problems_file = log_dir + '/sync_work_qids_by_olids_%s_problems.csv' % log_file_datetime
file_handler = logging.FileHandler(log_file)
file_handler.setLevel(logging.DEBUG)
file_handler.setFormatter(log_formatter)
logger.addHandler(file_handler)

with open(problems_file, mode='w', newline='', encoding='utf-8') as f:
    csv.writer(f).writerow(['ol_key', 'wikidata_ids', 'problem', 'details'])


def write_problem(ol_key: str, qids, problem: str, details: str = '') -> None:
    """
    Log a problem and add it to the problems CSV.

    :param ol_key: Open Library key the problem is about, e.g. /works/OL1W
    :param qids: Wikidata QIDs involved
    :param problem: short snake_case name of the problem
    :param details: anything else worth knowing
    """
    qids = ', '.join(sorted(qids))
    logger.error("%s for %s (wd %s): %s", problem, ol_key, qids, details)
    with open(problems_file, mode='a', newline='', encoding='utf-8') as f:
        csv.writer(f).writerow([ol_key, qids, problem, details])


def fetch_sparql_rows() -> list[dict]:
    """Return the QUERY's result rows, as {var: {'type': ..., 'value': ...}}."""
    response = requests.post(
        WDQS_ENDPOINT,
        data={'query': QUERY},
        headers={'Accept': 'application/sparql-results+json', 'User-Agent': USER_AGENT},
        timeout=300,
    )
    response.raise_for_status()
    return response.json()['results']['bindings']


def fetch_docs(ol: OpenLibrary, keys: list[str]) -> dict[str, dict]:
    """
    Return {key: doc} for the Open Library keys that exist, a batch at a time.

    :param ol: Open Library client
    :param keys: Open Library keys, e.g. /works/OL1W
    """
    docs = {}
    for i in range(0, len(keys), GET_MANY_BATCH_SIZE):
        path = '/api/get_many?' + urlencode({'keys': json.dumps(keys[i:i + GET_MANY_BATCH_SIZE])})
        docs.update(ol.get_ol_response(path).json()['result'])
    return docs


def sync_work_qids_by_olids(dry_run: bool = False, limit: int | None = None) -> None:
    """
    Find Wikidata items with an Open Library work ID and add their QID to that
    Open Library work.

    :param dry_run: don't save anything to Open Library
    :param limit: stop after this many Open Library works are edited
    """
    ol = OpenLibrary()

    # Group by Open Library work: {work key: QIDs of the Wikidata items listing it}
    work_key_qids = defaultdict(set)
    for row in fetch_sparql_rows():
        work_key_qids['/works/' + row['olid']['value']].add(row['item']['value'].split('/')[-1])
    logger.info("Found %d Open Library works listed on Wikidata", len(work_key_qids))

    # Fetch the works, then the works they redirect to until there are none left;
    # None marks redirect targets that don't exist, so they're not requested again
    docs = fetch_docs(ol, sorted(work_key_qids))
    while targets := sorted({
        doc['location'] for doc in docs.values()
        if doc and doc['type']['key'] == '/type/redirect' and doc.get('location') and doc['location'] not in docs
    }):
        fetched = fetch_docs(ol, targets)
        docs.update({key: fetched.get(key) for key in targets})

    # Regroup by the work each key ends at, so works redirecting to the same work pool their QIDs
    work_qids = {}
    for work_key, qids in work_key_qids.items():
        key, seen = work_key, set()
        while (work := docs.get(key)) and work['type']['key'] == '/type/redirect' and key not in seen:
            seen.add(key)
            key = work.get('location')
        if work is None or work['type']['key'] == '/type/redirect':
            write_problem(work_key, qids, 'openlibrary_work_not_found')
        elif work['type']['key'] != '/type/work':
            write_problem(work_key, qids, 'openlibrary_work_not_type_work', work['type']['key'])
        else:
            work_qids.setdefault(work['key'], (work, set()))[1].update(qids)

    works_modified = 0
    for work_key, (work, qids) in work_qids.items():
        if len(qids) > 1:
            write_problem(work_key, qids, 'multiple_wikidata_items_for_one_openlibrary_work')
            continue
        qid = next(iter(qids))
        existing_qids = work.get('identifiers', {}).get('wikidata', [])
        if qid in existing_qids:
            continue
        if existing_qids:
            write_problem(work_key, qids, 'openlibrary_work_has_other_wikidata_id', json.dumps(existing_qids))
            continue

        work.setdefault('identifiers', {})['wikidata'] = [qid]
        if not dry_run:
            response = ol.session.put(f'{ol.base_url}{work_key}.json', json.dumps({**work, '_comment': SAVE_COMMENT}))
            response.raise_for_status()
        logger.info("Added %s to %s", qid, work_key)
        works_modified += 1
        if limit and works_modified >= limit:
            logger.info("Hit limit of %s; Stopping.", limit)
            break
    logger.info("Updated %d Open Library works", works_modified)


if __name__ == "__main__":
    console_handler.setLevel(logging.INFO)

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--limit', type=int, default=None,
                        help='Limit the number of Open Library works edited')
    parser.add_argument('--dry-run', action='store_true',
                        help="Don't actually perform edits on Open Library")
    args = parser.parse_args()

    try:
        sync_work_qids_by_olids(dry_run=args.dry_run, limit=args.limit)
    except Exception as e:
        logger.exception("")
        raise e
