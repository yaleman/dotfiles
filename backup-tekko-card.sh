#!/usr/bin/env bash
# Read a Tekko whole SD card twice and verify a private remote image.
set -euo pipefail
umask 077

# Retain the original stock-card invocation; select the serial-pinned working
# card explicitly, discovering its disk identifier instead of assuming disk8.
profile=tf1
serial=
if [[ ${1:-} == --working ]]; then
    shift
    profile=working
    serial=0xd32fb9ac
    bytes=63864569856
    reader=$(system_profiler SPCardReaderDataType -json) || exit 1
    disk=$(plutil -extract SPCardReaderDataType.0._items.0.bsd_name raw -o - - <<< "$reader") || exit 1
    host=${1:-fileserver.housenet.yaleman.org}
    dir=${2:-/pool/storage/_Projects/tekko-one-backups}
    [[ $# -le 2 ]] || exit 2
else
    disk=${1:-disk8}
    bytes=${2:-52441382912}
    host=${3:-fileserver.housenet.yaleman.org}
    dir=${4:-/pool/storage/_Projects/tekko-one-backups}
    [[ $# -le 4 ]] || exit 2
fi
[[ $disk =~ ^disk[0-9]+$ && $bytes =~ ^[1-9][0-9]*$ ]] || exit 2
[[ $host =~ ^[a-zA-Z0-9][a-zA-Z0-9.-]*$ && $dir =~ ^/[a-zA-Z0-9/_-]+$ ]] || exit 2
name=tekko-one-$profile-$(date +%Y%m%d-%H%M%S).img

fail() {
    printf '%s\n' "$*" >&2
    exit 1
}

# macOS calls its built-in reader Internal; validate actual removable media.
check_disk() {
    local info reader
    info=$(diskutil info -plist "/dev/$disk") || fail "Cannot inspect $disk"
    [[ $(plutil -extract WholeDisk raw -o - - <<< "$info") == true ]] || fail "Card identity check failed: $disk"
    [[ $(plutil -extract RemovableMedia raw -o - - <<< "$info") == true ]] || fail "Card identity check failed: $disk"
    [[ $(plutil -extract BusProtocol raw -o - - <<< "$info") == "Secure Digital" ]] || fail "Card identity check failed: $disk"
    [[ $(plutil -extract MediaName raw -o - - <<< "$info") == "Built In SDXC Reader" ]] || fail "Card identity check failed: $disk"
    [[ $(plutil -extract TotalSize raw -o - - <<< "$info") == "$bytes" ]] || fail "Card identity check failed: $disk"
    if [[ -n $serial ]]; then
        reader=$(system_profiler SPCardReaderDataType -json) || exit 1
        [[ $(plutil -extract SPCardReaderDataType.0._items.0.bsd_name raw -o - - <<< "$reader") == "$disk" ]] || fail "Card identity check failed: $disk"
        [[ $(plutil -extract SPCardReaderDataType.0._items.0.spcardreader_card_serialnumber raw -o - - <<< "$reader") == "$serial" ]] || fail "Card identity check failed: $disk"
    fi
}
check_disk
diskutil info "/dev/$disk"
if [[ -n $serial ]]; then
    printf 'Working card: %s (%s bytes), destination %s:%s/%s\n' "$serial" "$bytes" "$host" "$dir" "$name"
    read -r -p "Type $serial to back up the working card: " answer
    [[ $answer == "$serial" ]] || exit 1
elif [[ ${TEKKO_CONFIRMED_DISK:-} != "$disk" ]]; then
    read -r -p "Type $disk to image this card: " answer
    [[ $answer == "$disk" ]] || exit 1
fi

ssh -o BatchMode=yes "$host" "umask 077; mkdir -p '$dir' && test ! -e '$dir/$name' && test ! -e '$dir/$name.partial' && test ! -e '$dir/$name.sha256'" || fail "Backup operation failed; any partial image retained"
available=$(ssh -o BatchMode=yes "$host" "df -Pk '$dir' | tail -1 | awk '{print \$4}'") || fail "Backup operation failed; any partial image retained"
[[ $available =~ ^[0-9]+$ && $((available * 1024)) -ge $bytes ]] || fail "Insufficient space on fileserver"
diskutil unmountDisk "/dev/$disk" || fail "Backup operation failed; any partial image retained"
check_disk
sudo -v || fail "Backup operation failed; any partial image retained"
check_disk
# noclobber: preserve any failed partial image, never overwrite.
sudo dd if="/dev/r$disk" bs=4m | ssh -o BatchMode=yes "$host" "umask 077; set -C; cat > '$dir/$name.partial'" || fail "Backup operation failed; any partial image retained"
remote_bytes=$(ssh -o BatchMode=yes "$host" "wc -c < '$dir/$name.partial'") || fail "Backup operation failed; any partial image retained"
[[ $remote_bytes -eq $bytes ]] || fail "Remote image size mismatch; partial retained"
check_disk
local_hash=$(sudo shasum -a 256 "/dev/r$disk" | awk '{print $1}') || fail "Backup operation failed; any partial image retained"
check_disk
remote_hash=$(ssh -o BatchMode=yes "$host" "sha256sum '$dir/$name.partial'" | awk '{print $1}') || fail "Backup operation failed; any partial image retained"
[[ $local_hash =~ ^[0-9a-f]{64}$ && $local_hash == "$remote_hash" ]] || fail "SHA-256 mismatch; partial retained"
ssh -o BatchMode=yes "$host" "umask 077; cd '$dir' && mv -n '$name.partial' '$name' && test ! -e '$name.partial' && set -C && printf '%s  %s\n' '$remote_hash' '$name' > '$name.sha256'" || fail "Backup operation failed; any partial image retained"
printf 'Verified backup: %s:%s/%s\nSHA-256: %s\n' "$host" "$dir" "$name" "$remote_hash"
