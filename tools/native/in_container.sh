#!/usr/bin/env bash
# Runs a program in a container that is there already, as if it ran here: in the same folder, with the
# same input, the same limit of processor time and the same variables that tests set.
#
#   NATIVE_CONTAINER=NAME tools/native/in_container.sh PROGRAM ARG ...
#
# The current folder and the program have to be at the same place in the container. For NATIVE_RUN, see
# check.py. linux_check.sh starts such a container.
set -uo pipefail

variables=()
while read -r name; do
  # Nothing else of the environment is any business of the container.
  case "$name" in TW_* | TWINKLE_* | LIBRARY_CHECK* | NO_COLOR) variables+=(-e "$name") ;; esac
done < <(compgen -e)
docker exec -i -w "$PWD" ${variables[@]+"${variables[@]}"} "$NATIVE_CONTAINER" \
  sh -c 'ulimit -S -t "$0"; exec "$@"' "$(ulimit -S -t)" "$@"
code=$?
# The signal for too much processor time gets lost on the way.
[ $code -eq $((128 + $(kill -l XCPU))) ] && kill -XCPU $$
exit $code
