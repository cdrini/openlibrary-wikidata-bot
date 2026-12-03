// Runs a shell script with the HTTPS_PROXY_CREDENTIALS_ID login, if any, added to
// HTTPS_PROXY. Tracing is off while it's added: Jenkins masks the raw password in
// the log, but not its URL-encoded form. Python's HTTP clients prefer a lowercase
// https_proxy, so that's set too, in case the agent defines one.
def shWithProxyCredentials(String script) {
  if (!params.HTTPS_PROXY_CREDENTIALS_ID) {
    sh script
    return
  }
  withCredentials([usernamePassword(credentialsId: params.HTTPS_PROXY_CREDENTIALS_ID, usernameVariable: 'HTTPS_PROXY_USERNAME', passwordVariable: 'HTTPS_PROXY_PASSWORD')]) {
    sh '''
      set +x
      HTTPS_PROXY="$(python3 add-proxy-credentials.py)"
      export HTTPS_PROXY https_proxy="$HTTPS_PROXY"
      unset HTTPS_PROXY_USERNAME HTTPS_PROXY_PASSWORD
      set -x
    ''' + script
  }
}

pipeline {
  parameters {
      string(name: 'PIP_INDEX_URL', defaultValue: '')
      string(name: 'APT_MIRROR', defaultValue: '', description: 'An apt mirror url, if needed')
      string(name: 'HTTPS_PROXY', defaultValue: '', description: 'An HTTPS proxy URL, if needed')
      string(name: 'HTTPS_PROXY_CREDENTIALS_ID', defaultValue: '', description: 'ID of a username/password credential to log in to HTTPS_PROXY with while the jobs run, if needed')
      string(name: 'NO_PROXY', defaultValue: '', description: 'A comma-separated list of hosts to not proxy')
      booleanParam(name: 'RUN_SYNC_EDITION_OLIDS_BY_ISBNS', defaultValue: true, description: 'Run sync_edition_olids_by_isbns job')
      string(name: 'SYNC_EDITION_OLIDS_BY_ISBNS_LIMIT', defaultValue: '', description: 'Max edits per site for sync_edition_olids_by_isbns; empty for no limit')
      booleanParam(name: 'RUN_SYNC_AUTHOR_IDENTIFIERS_FROM_WIKIDATA', defaultValue: true, description: 'Run sync_author_identifiers_from_wikidata job')
  }
  agent {
    dockerfile {
      filename 'Dockerfile'
      additionalBuildArgs """\
        --build-arg PIP_INDEX_URL='${params.PIP_INDEX_URL}' \
        --build-arg APT_MIRROR='${params.APT_MIRROR}' \
        --build-arg HTTPS_PROXY='${params.HTTPS_PROXY}' \
        --build-arg NO_PROXY='${params.NO_PROXY}' \
      """
    }
  }
  environment {
    PYWIKIBOT_DIR='/pywikibot'
    HTTPS_PROXY = "${params.HTTPS_PROXY}"
    NO_PROXY = "${params.NO_PROXY}"
  }
  stages {
    stage('Setup') {
      steps {
        withCredentials([usernamePassword(credentialsId: 'openlibrary-bot-credentials', usernameVariable: 'USERNAME', passwordVariable: 'PASSWORD')]) {
          // Single-quoted so the shell, not Groovy, expands the credentials
          shWithProxyCredentials '''
            mkdir "$PYWIKIBOT_DIR"
            pwb generate_user_files -family:wikidata -lang:wikidata -user:"$USERNAME" -dir:"$PYWIKIBOT_DIR"
            echo 'password_file = "user-password.cfg"' >> "$PYWIKIBOT_DIR/user-config.py"
            # pywikibot reads the password from here when logging in; keep it private
            (umask 077 && python3 -c 'import os; print(repr((os.environ["USERNAME"], os.environ["PASSWORD"])))' > "$PYWIKIBOT_DIR/user-password.cfg")
            # Fail early on bad credentials rather than at the job's first edit
            pwb login
          '''
        }
        withCredentials([usernamePassword(credentialsId: 'wikidata-bot-credentials', usernameVariable: 'USERNAME', passwordVariable: 'PASSWORD')]) {
          shWithProxyCredentials 'python3 configure-openlibrary-client.py'
        }
      }
    }
    stage('Run Job') {
      when {
        expression { params.RUN_SYNC_EDITION_OLIDS_BY_ISBNS }
      }
      steps {
        // Build parameters are also env vars; reading the limit in the shell keeps it out of Groovy interpolation
        shWithProxyCredentials 'python3 openlibrary-wikidata-bot/jobs/sync_edition_olids_by_isbns.py ${SYNC_EDITION_OLIDS_BY_ISBNS_LIMIT:+--limit="$SYNC_EDITION_OLIDS_BY_ISBNS_LIMIT"}'
      }
    }
    stage('sync_author_identifiers_from_wikidata') {
      when {
        expression { params.RUN_SYNC_AUTHOR_IDENTIFIERS_FROM_WIKIDATA }
      }
      steps {
        // Streams and decompresses the dump; fails on HTTP errors and honours HTTPS_PROXY
        shWithProxyCredentials '''
          python3 -c 'import gzip, shutil, sys, urllib.request; shutil.copyfileobj(gzip.open(urllib.request.urlopen(sys.argv[1])), sys.stdout.buffer)' \
            "https://openlibrary.org/data/ol_dump_wikidata_latest.txt.gz" > ol_dump_wikidata.tsv
        '''
        shWithProxyCredentials 'python3 openlibrary-wikidata-bot/jobs/sync_author_identifiers_from_wikidata.py --sql-path="ol_dump_wikidata.tsv"'
      }
    }
  }
  post {
    always {
      archiveArtifacts artifacts: 'logs/jobs/sync_edition_olids_by_isbns/*', allowEmptyArchive: true
      archiveArtifacts artifacts: 'logs/jobs/sync_author_identifiers_from_wikidata/*', allowEmptyArchive: true
      deleteDir() // Delete the workspace
    }
  }
}
