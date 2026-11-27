#!/usr/bin/env bash
set -euo pipefail
# Resolve the project-pinned engine from the calling checkout, not the inventory tree.
project=$PWD
cd "$1"
git check-ref-format "refs/heads/$CW_BRANCH"
args=(--inventory "$PWD/deployments.toml" --environment "$CW_ENVIRONMENT" --service "$CW_SERVICE"
      --sequence "$CW_SEQUENCE" --deployment-id "$CW_DEPLOYMENT_ID" --status "$CW_STATUS")
if [[ -n "$CW_COMMIT" ]]; then args+=(--commit "$CW_COMMIT"); fi
for attempt in 1 2 3 4; do
    git fetch --quiet origin "refs/heads/$CW_BRANCH"
    git switch --quiet --detach FETCH_HEAD
    "$CW_BINARY" --repo "$project" deployment record "${args[@]}"
    git add -- deployments.toml
    if git diff --cached --quiet; then
        echo "revision=$(git rev-parse HEAD)" >> "$GITHUB_OUTPUT"
        exit 0
    fi
    git -c user.name=CodeWizh -c user.email=codewizh@users.noreply.github.com commit --quiet -m "Record $CW_ENVIRONMENT/$CW_SERVICE rollout $CW_SEQUENCE"
    if git push --quiet origin "HEAD:refs/heads/$CW_BRANCH"; then
        echo "revision=$(git rev-parse HEAD)" >> "$GITHUB_OUTPUT"
        exit 0
    fi
done
echo "Inventory branch advanced repeatedly. Retry this rollout record." >&2
exit 1
