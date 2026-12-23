#!/usr/bin/env bash
# Apply $LEADS to the data and prepare a release if one is due. Run twice by
# share-leads.yml with the same input: once to test the result, once to publish it.
set -euo pipefail
tmp="${RUNNER_TEMP:?}"
printf '%s' "${LEADS:?}" > "${tmp}/leads.json"
python scripts/shared_answers.py update "${tmp}/leads.json"
python scripts/build_endpoints.py
python scripts/shared_answers.py release > "${tmp}/version"
