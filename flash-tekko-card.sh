#!/usr/bin/env bash
# Flash the verified goodluckOS A23 Esisla panel 1 image to the replacement SD card.
set -euo pipefail

disk=${1:-disk8}
image=${2:-"$HOME/Downloads/goodluckOS-GA36-MB-A23-Esisla-panel1-0.1.0.img"}
expected_size=63864569856
expected_serial=0xd32fb9ac
image_size=1073741824
expected_hash=b0bbdec9e565a2755ffcb05146e631f26583ac332daf49981ef6df7de43b0362
[[ $disk =~ ^disk[0-9]+$ ]]
[[ -f $image && $(stat -f %z "$image") == "$image_size" ]]
[[ $(shasum -a 256 "$image" | awk '{print $1}') == "$expected_hash" ]]

check_disk() {
    local info reader
    info=$(diskutil info -plist "/dev/$disk")
    [[ $(plutil -extract WholeDisk raw -o - - <<< "$info") == true ]]
    [[ $(plutil -extract RemovableMedia raw -o - - <<< "$info") == true ]]
    [[ $(plutil -extract BusProtocol raw -o - - <<< "$info") == "Secure Digital" ]]
    [[ $(plutil -extract TotalSize raw -o - - <<< "$info") == "$expected_size" ]]
    reader=$(system_profiler SPCardReaderDataType -json)
    [[ $(plutil -extract SPCardReaderDataType.0._items.0.bsd_name raw -o - - <<< "$reader") == "$disk" ]]
    [[ $(plutil -extract SPCardReaderDataType.0._items.0.spcardreader_card_serialnumber raw -o - - <<< "$reader") == "$expected_serial" ]]
}
check_disk
diskutil info "/dev/$disk"
# Explicitly confirm the exact replacement card, never the stock card.
if [[ ${TEKKO_CONFIRMED_REPLACEMENT:-} != "$expected_serial" ]]; then
    read -r -p "Type $expected_serial to OVERWRITE the replacement SD card: " answer
    [[ $answer == "$expected_serial" ]]
fi
sudo -v
check_disk
diskutil unmountDisk "/dev/$disk"
check_disk
sudo dd if="$image" of="/dev/r$disk" bs=4m
sync
diskutil unmountDisk "/dev/$disk"
check_disk
# Read exactly 1 GiB back, not the entire 64 GB device.
actual=$(sudo dd if="/dev/r$disk" bs=4m count=256 | shasum -a 256 | awk '{print $1}')
[[ $actual == "$expected_hash" ]]
printf 'Verified firmware image: %s\nSHA-256: %s\n' "$disk" "$actual"
diskutil eject "/dev/$disk"
