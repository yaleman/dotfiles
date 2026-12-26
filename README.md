# My dotfiles

## SBS On Demand and ABC iview

`sbs-dlp` lists episode URLs from SBS On Demand and ABC iview show pages.
ABC show URLs include all listed seasons; `/show/NAME/series/NUMBER` selects
one season, and `/video/ID` selects one episode. Use `--json` for metadata.

```sh
sbs-dlp --download --subs https://iview.abc.net.au/show/state-of-man
```

Use `--output-dir` to select an existing download directory and
`--cookies-from-browser BROWSER` when browser authentication is needed.
`--handler` and `--login` control SBS downloads; ABC uses standard yt-dlp.

## How Many Tabs

### Configuration

Copy `howmanytabs.plist.example` to `~/.config/howmanytabs.plist`.

Add `howmanytabs.sh` to your cron.

Hey yale, if the logs don't show up use the right token. :smile:

## Cleanup and disk estimates

Run `mise run cleanup:estimate` before cleanup to inspect allocated space by
category. It is read-only and does not start container services. The
disjoint full-cache subtotal excludes upper bounds and optional categories;
APFS snapshots, clones, and hard links mean the actual reclaimed volume
space can differ. Project build/dependency directories are candidates, not
a guarantee that all are eligible for the existing cleanup tools.
JavaScript dependency trees, pnpm cache, downloaded models, simulator data
and device support are listed separately and not added to regular cleanup.
The generic `mise run cleanup` remains an explicit destructive operation.

## Tekko One working SD card backup

On M2, shut down the handheld cleanly and insert the replacement SD card
in the built-in card reader. Run:

```sh
cd ~/Projects/dotfiles
./backup-tekko-card.sh --working
```

The script discovers the disk identifier, requires the registered SanDisk
serial `0xd32fb9ac` and exact capacity 63,864,569,856 bytes, and prompts
for the serial and administrative password. It unmounts the card and
streams a full read-only raw image over SSH directly to
`fileserver.housenet.yaleman.org:/pool/storage/_Projects/tekko-one-backups/`
(named `tekko-one-working-YYYYMMDD-HHMMSS.img`). It checks remote size
and compares SHA-256 against a second full read of the card before
promoting the partial image and creating its checksum sidecar.
It never writes to the card or overwrites an existing backup. Keep the
original stock image separately. Allow roughly 60 GiB for each backup
and time for two complete card reads. Do not eject the card until the
script finishes; failed partial images are retained for inspection.

The original stock-card invocation remains available with an explicit
disk and byte count. No scheduled service is installed.
