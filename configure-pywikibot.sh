#!/bin/sh
# Configure pywikibot in $PYWIKIBOT_DIR to log in to Wikidata as $USERNAME with
# $PASSWORD, then log in to check the credentials work.
set -eu

mkdir -p "$PYWIKIBOT_DIR"
pwb generate_user_files -family:wikidata -lang:wikidata -user:"$USERNAME" -dir:"$PYWIKIBOT_DIR"
echo 'password_file = "user-password.cfg"' >> "$PYWIKIBOT_DIR/user-config.py"
# pywikibot reads the password from here when logging in; keep it private
(umask 077 && python3 -c 'import os; print(repr((os.environ["USERNAME"], os.environ["PASSWORD"])))' > "$PYWIKIBOT_DIR/user-password.cfg")
# Fail early on bad credentials rather than at the job's first edit
pwb login
