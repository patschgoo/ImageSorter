#!/bin/sh
# Starts ImageSorter in the container as an ordinary user, not as root.
#
# The user is PUID/PGID when they are set; otherwise the owner of the first photo folder (or of
# the first folder inside it), so files it writes (the index in /data, phone uploads) belong to
# the same user as the photos. PUID=0 keeps running as root. If that user cannot read a photo
# folder, it says so in the log and runs as root as before, so nothing that worked stops working.
set -eu

if [ "$(id -u)" != 0 ]; then
    exec "$@"                       # started with `user:` already: nothing to change
fi

folders=$(printf '%s' "${IMAGESORTER_FOLDERS:-/photos}" | tr ':' ' ')
data="${IMAGESORTER_DATA:-/data}"

owner() {
    for d in $folders; do
        for x in "$d" "$d"/*; do
            [ -e "$x" ] || continue
            u=$(stat -c %u "$x"); g=$(stat -c %g "$x")
            if [ "$u" != 0 ]; then echo "$u $g"; return; fi
        done
    done
    echo "1000 1000"
}

if [ -n "${PUID:-}" ]; then
    uid="$PUID"; gid="${PGID:-$PUID}"
else
    set -- $(owner) "$@"; uid=$1; gid=$2; shift 2
fi

if [ "$uid" = 0 ]; then
    exec "$@"
fi

for d in $folders; do
    if [ -d "$d" ] && ! setpriv --reuid="$uid" --regid="$gid" --clear-groups ls "$d" >/dev/null 2>&1; then
        echo "ImageSorter: user $uid cannot read $d, so it runs as root as before." \
             "Set PUID and PGID to a user who can read your photos (docs/NAS.md)." >&2
        exec "$@"
    fi
done

mkdir -p "$data"
# The index made by older versions (as root) is handed over once; later starts skip this.
if [ "$(cat "$data/.owner" 2>/dev/null || true)" != "$uid:$gid" ] || [ "$(stat -c %u "$data")" != "$uid" ]; then
    chown -R "$uid:$gid" "$data"
    echo "$uid:$gid" > "$data/.owner" && chown "$uid:$gid" "$data/.owner"
fi
export HOME=/tmp
exec setpriv --reuid="$uid" --regid="$gid" --clear-groups "$@"
