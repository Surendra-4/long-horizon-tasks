#!/bin/bash

PATH=/usr/sbin:/usr/bin:/sbin:/bin
export PATH
cd /

out=/logs/verifier
ready=1
status=1

running() {
  ps -L -o stat= -u "$1" -U "$1" 2>/dev/null | grep -qv '^Z'
}

stop_account() {
  local tries=0
  pkill -KILL -u "$1"
  pkill -KILL -U "$1"
  while running "$1"; do
    tries=$((tries + 1))
    [ "$tries" -gt 400 ] && return 1
    pkill -KILL -u "$1"
    pkill -KILL -U "$1"
    sleep 0.05
  done
  return 0
}

# Nothing started during the session keeps running.
stop_account agent || ready=0
stop_account nobody || ready=0

# Result and test directories are root-only; the result starts as a failure.
oldest=$(find /tests -printf '%C@\n' 2>/dev/null | sort -n | head -n 1)
before=""
for dir in /logs/agent /logs/artifacts; do
  if [ -d "$dir" ] && [ ! -L "$dir" ]; then
    before="$before$(stat -c '%u:%g %a' "$dir") $dir"$'\n'
  fi
done
[ -L "$out" ] && rm -f "$out"
mkdir -p "$out"
chown -hR root:root /tests
for dir in /tests "$out" /logs/agent /logs/artifacts; do
  if [ -d "$dir" ] && [ ! -L "$dir" ]; then
    chown root:root "$dir"
    chmod 700 "$dir"
  fi
done
console=$(stat -L -c '%i' /proc/$$/fd/1 2>/dev/null)
find "$out" -mindepth 1 ! \( -type f -user root -links 1 -inum "${console:-0}" \) -delete
echo 0 > "$out/reward.txt"

# Files the session account created after the test files began to arrive are removed.
if [ -n "$oldest" ] && find /tests -maxdepth 0 -newerct "@$oldest" >/dev/null 2>&1; then
  find / -xdev -user agent -newerct "@$oldest" -delete 2>/dev/null
else
  ready=0
fi

# The submitted tree becomes read-only and the sample history is gone.
chown -hR root:root /app /home/agent
chmod -R a+rX,go-w,ug-s /app
chmod 700 /home/agent
[ -L /app/data ] || rm -rf /app/data/deliveries

# Where the job replaces a vendor program, that program and the whole sample are gone too,
# and the reference data is the shipped copy whatever was done to it during the session.
if [ -d /tests/vendor ]; then
  rm -rf /opt/vendor /app/data /app/config
  cp -R /tests/vendor/config /app/config || ready=0
  chown -hR root:root /app/config
  chmod -R a+rX,go-w,ug-s /app/config
  if [ -e /opt/vendor ] || [ -L /opt/vendor ] || [ -e /app/data ] || [ -L /app/data ] ||
     [ -L /app/config ] || [ ! -d /app/config ]; then
    ready=0
  fi
fi

# Shared scratch space is empty.
for dir in /tmp /var/tmp /dev/shm /run/lock /dev/mqueue; do
  if [ -d "$dir" ] && [ ! -L "$dir" ]; then
    find "$dir" -mindepth 1 -delete 2>/dev/null
  fi
done
ipcrm --all >/dev/null 2>&1 || true

# Replay the daily runs and compare every report with the legacy rebuild.
if [ "$ready" = 1 ]; then
  env -i PATH=/usr/bin:/bin LANG=C.UTF-8 TZ=UTC \
    /usr/bin/python3 -I -S /tests/run_checks.py "$out" > "$out/test-output.txt" 2>&1
  status=$?
else
  echo "environment could not be secured; nothing was run" > "$out/test-output.txt"
fi
cat "$out/test-output.txt"

stop_account agent
stop_account nobody
rm -rf "$out/reward.json" "$out/reward.txt"
if [ "$status" = 0 ]; then
  echo 1 > "$out/reward.txt"
else
  echo 0 > "$out/reward.txt"
fi
chmod 755 "$out"
chmod -R a+rX "$out"
while read -r owner mode dir; do
  if [ -n "$dir" ]; then
    chown "$owner" "$dir"
    chmod "$mode" "$dir"
  fi
done <<< "$before"

exit 0
