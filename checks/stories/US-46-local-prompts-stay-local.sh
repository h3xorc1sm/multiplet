#!/usr/bin/env bash
# story: US-46 With a local model, prompts stay on the machine
# scope: open
# timeout: 1200
source "$(dirname "$0")/lib.sh"
# Run the node and a local model fixture in a dedicated VM or network namespace.
is_hosted && skip "needs a self-hosted node"
node_root || skip "needs STORY_NODE_SHELL in the isolated node's network namespace"
[[ ${STORY_ISOLATED_NODE:-0} == 1 ]] || skip "needs a dedicated test VM or network namespace"
[[ -n ${STORY_LOCAL_MODEL:-} && -n ${STORY_LOCAL_MODEL_DEST:-} ]] || skip "set STORY_LOCAL_MODEL and STORY_LOCAL_MODEL_DEST (tcp/IP/PORT)"
on_node "command -v python3 && command -v nft" >/dev/null || skip "destination observation needs python3 and nft on the test node"
table=mplocal_$(od -An -N8 -tx1 /dev/urandom | tr -d ' \n')
read -ra services <<< "${STORY_LOCAL_SUPPORT_DESTS:-}"
observer() {
  local args
  printf -v args ' %q' "$@"
  on_node "python3 -$args <<'OBSERVE_PY'
$(cat "$STORIES_DIR/fixtures/local_destinations.py")
OBSERVE_PY"
}
observer start "$table" "$STORY_LOCAL_MODEL_DEST" "${services[@]}" || fail "could not install destination observation"
trap 'observer stop "$table" || echo "could not remove observation table $table" >&2; cleanup' EXIT
canary="mplocal$RANDOM$RANDOM"
cat >"$TMP/f.yaml" <<YAML
apiVersion: fleet/v1
kind: Fleet
metadata: {name: $(fleet_name local)}
spec:
  command: "Repeat this word in a publish: $canary. Then wait 600 seconds."
  model: $STORY_LOCAL_MODEL
  lifetime: {seconds: 400}
  network: {default: {egress: none}}
  agents:
    - {name: a, vm: none}
YAML
launch_running "$TMP/f.yaml" local
wait_outbox "$FLEET" "(.text // \"\" | test(\"$canary\"))" 240 && ok "the fleet ran on the local model" || bad "the local-model fleet did not publish"
sleep 60
if observer check "$table" "$STORY_LOCAL_MODEL_DEST" "${services[@]}"; then
  ok "model traffic observed and every outbound destination was declared"
else
  bad "outbound destination observation failed"
fi
finish
