#!/usr/bin/env bash
# Read a Tekko whole SD card twice and verify a private remote image.
set -euo pipefail
umask 077

disk=${1:-disk8}
bytes=${2:-52441382912}
host=${3:-fileserver.housenet.yaleman.org}
dir=${4:-/pool/storage/_Projects/tekko-one-backups}
[[ $disk =~ ^disk[0-9]+$ && $bytes =~ ^[1-9][0-9]*$ ]] || exit 2
[[ $host =~ ^[a-zA-Z0-9][a-zA-Z0-9.-]*$ && $dir =~ ^/[a-zA-Z0-9/_-]+$ ]] || exit 2
name=tekko-one-tf1-$(date +%Y%m%d-%H%M%S).img

# macOS calls its built-in reader Internal; validate actual removable media.
check_disk() {
    local info
    info=$(diskutil info -plist "/dev/$disk")
    [[ $(plutil -extract WholeDisk raw -o - - <<< "$info") == true ]]
    [[ $(plutil -extract RemovableMedia raw -o - - <<< "$info") == true ]]
    [[ $(plutil -extract BusProtocol raw -o - - <<< "$info") == "Secure Digital" ]]
    [[ $(plutil -extract MediaName raw -o - - <<< "$info") == "Built In SDXC Reader" ]]
    [[ $(plutil -extract TotalSize raw -o - - <<< "$info") == "$bytes" ]]
}
check_disk
diskutil info "/dev/$disk"
if [[ ${TEKKO_CONFIRMED_DISK:-} != "$disk" ]]; then
    read -r -p "Type $disk to image this card: " answer
    [[ $answer == "$disk" ]] || exit 1
fi

ssh -o BatchMode=yes "$host" "umask 077; mkdir -p '$dir' && test ! -e '$dir/$name' && test ! -e '$dir/$name.partial'"
available=$(ssh -o BatchMode=yes "$host" "df -Pk '$dir' | tail -1 | awk '{print \$4}'")
[[ $available =~ ^[0-9]+$ && $((available * 1024)) -ge $bytes ]]
diskutil unmountDisk "/dev/$disk"
check_disk
sudo -v
# noclobber: preserve any failed partial image, never overwrite.
sudo dd if="/dev/r$disk" bs=4m | ssh -o BatchMode=yes "$host" "umask 077; set -C; cat > '$dir/$name.partial'"
remote_bytes=$(ssh -o BatchMode=yes "$host" "wc -c < '$dir/$name.partial'")
[[ $remote_bytes -eq $bytes ]]
check_disk
local_hash=$(sudo shasum -a 256 "/dev/r$disk" | awk '{print $1}')
remote_hash=$(ssh -o BatchMode=yes "$host" "sha256sum '$dir/$name.partial'" | awk '{print $1}')
[[ $local_hash =~ ^[0-9a-f]{64}$ && $local_hash == "$remote_hash" ]]
ssh -o BatchMode=yes "$host" "umask 077; cd '$dir' && mv -n '$name.partial' '$name' && test ! -e '$name.partial' && set -C && printf '%s  %s\n' '$remote_hash' '$name' > '$name.sha256'"
printf 'Verified backup: %s:%s/%s\nSHA-256: %s\n' "$host" "$dir" "$name" "$remote_hash"
