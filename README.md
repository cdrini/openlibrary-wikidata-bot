This bot operates on Open Library and Wikidata, doing some sync/cleanup tasks between the two.

## Usage

1. Start Jenkins:

```sh
docker run \
  -u root \
  --rm \
  -d \
  -p 8080:8080 \
  -p 50000:50000 \
  -v /var/run/docker.sock:/var/run/docker.sock \
  --name jenkins \
  jenkinsci/blueocean
```

2. Follow the steps here to finish setting up Jenkins: https://jenkins.io/doc/book/installing/#setup-wizard
3. Each job under `openlibrary-wikidata-bot/jobs/<job_name>/` has its own `Jenkinsfile`. For each job to run, create a Pipeline Project from git following these steps, setting its Script Path to `openlibrary-wikidata-bot/jobs/<job_name>/Jenkinsfile`: https://jenkins.io/doc/book/pipeline/getting-started/#defining-a-pipeline-in-scm
4. In Jenkins, go to `/credentials/store/system/` on Jenkins, and create new credentials:
- `openlibrary-bot-credentials` (how `OpenLibraryBot` should log in to Wikidata; only `sync_edition_olids_by_isbns` edits Wikidata)
- `wikidata-bot-credentials` (how `WikidataBot` should log in to Open Library)
5. Run the pipelines!

## Tests

```sh
pip install -r requirements-test.txt
pytest
```

Tests can't reach the network (`--disable-socket`). Each job has its own directory under
`tests/jobs/<job_name>/` holding its tests, the fakes and fixtures they use (`conftest.py`), and
real Wikidata/Open Library responses recorded in `fixtures/`. Fixtures shared by every job live
in `tests/conftest.py`, including the replay of each job's `fixtures/openlibrary_responses.json`.
To re-record a job's fixtures (sequential, rate-limited requests; helpers in `tests/recording.py`):

```sh
PYWIKIBOT_NO_USER_CONFIG=1 python tests/jobs/<job_name>/record_fixtures.py
```
