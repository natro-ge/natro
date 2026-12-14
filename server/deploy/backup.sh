#!/bin/sh
# Nightly copy of what's his and can't be got back (memory, notes, reminders, routines, watchers, places, cards, the copy of his workout log, and
# her keys and sign-ins), run by cron as the natro user:
#   30 3 * * * /home/natro/natro/server/deploy/backup.sh
# Encrypted with age to the public key in ~/natro/backup-recipient.txt: the VPS can write a backup but not read one;
# the key that reads them is on his PC only (%LOCALAPPDATA%\Natro\backup-key.txt). Without that file the backup isn't
# encrypted, and then .env and tokens/ are left out. Keeps the newest KEEP in ~/backups; the PC pulls the newest
# (scripts/pull-backups.ps1) and keeps as many. scripts/restore-backup.py reads one back.
set -e
KEEP=3
cd "$HOME/natro"
mkdir -p "$HOME/backups"
recipients="$HOME/natro/backup-recipient.txt"
out="$HOME/backups/natro-$(date +%F).tar.gz"
# Only what's there: tar fails on what isn't.
set -- memory notes
for kept in reminders.json routines.json watchers.json places.json place_actions.json briefing.json devices.json cards gym; do
    if [ -e "$kept" ]; then
        set -- "$@" "$kept"
    fi
done
if [ -s "$recipients" ] && command -v age >/dev/null 2>&1; then
    for secret in .env tokens; do
        if [ -e "$secret" ]; then
            set -- "$@" "$secret"
        fi
    done
    tar czf - --exclude=.stversions "$@" | age -R "$recipients" -o "$out.age.part"
    mv "$out.age.part" "$out.age"
else
    echo "backup.sh: no $recipients (or no age): not encrypted, and without .env and tokens/" >&2
    tar czf "$out" --exclude=.stversions "$@"
fi
# The newest KEEP, whichever kind.
ls -1t "$HOME/backups"/natro-*.tar.gz* 2>/dev/null | tail -n +$((KEEP + 1)) | while read -r old; do
    rm -f "$old"
done
