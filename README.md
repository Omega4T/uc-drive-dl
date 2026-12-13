# UC Drive Downloader

Downloader for UC Drive (drive.ucweb.com) share links, built on the public web
API the drive's own frontend uses. Pure HTTP: no browser is needed for the
normal flow.

## Features

- List a share link anonymously (no login needed to browse).
- Save share files into your own drive and fetch their signed download URL.
- Resumable downloads (`.part` + HTTP Range), size verification, retries.
- Interactive picker: numbered menu by default, optional full-screen curses UI
  (`--tui`).
- One-by-one or batch download modes.
- Optional headless-browser fallback (`--browser`) for the rare case the HTTP
  flow breaks.

## Requirements

- Python 3.10+
- `requests`
- optional: `rich` (nicer UI), `patchright` (browser fallback only)

## Install

```bash
git clone https://github.com/<you>/uc-drive-dl
cd uc-drive-dl
python3 -m pip install -e .
# optional extras
python3 -m pip install -e ".[rich]"
```

Or just run it from the checkout:

```bash
python3 -m uc_drive_dl
```

## Cookies

Saving and downloading require a logged-in UC Drive session. Export cookies
from your browser (Netscape `cookies.txt` or a JSON array of
`{name, value, domain, path}`) and either pass `--cookies cookies.txt` or drop
the file at `~/.config/uc_drive_dl/cookies.txt` (auto-detected).

Only `.ucweb.com` cookies are needed. Keep that file private.

## Usage

```bash
uc-drive-dl                              # interactive: paste link, pick files
uc-drive-dl "https://drive.ucweb.com/s/abc123" --list
uc-drive-dl "https://drive.ucweb.com/s/abc123" -o ~/Downloads/uc
uc-drive-dl "https://drive.ucweb.com/s/abc123" --only "part1"
uc-drive-dl "https://drive.ucweb.com/s/abc123" --no-save   # already in your drive
uc-drive-dl "https://drive.ucweb.com/s/abc123" -i --tui    # curses picker
```

The output directory defaults to `~/Downloads/uc_download`.

## How it works

1. Share listing: `POST /1/clouddrive/share/sharepage/v2/detail` (plaintext).
2. Save to drive: `POST /1/clouddrive/share/sharepage/save`, then poll
   `GET /1/clouddrive/task` until the task finishes.
3. Download URL: `POST /1/clouddrive/file/download` with the saved file ids.
4. Download the signed OSS URL with Range/resume support.

The own-drive endpoints return encrypted bodies unless the request sends
`X-U-Req-Res-Encoding: no`; the client always sends it.

## Limitations

- UC Drive can change its API at any time; this is a reverse-engineered
  integration and may break without notice.
- A logged-in session is required for saving/downloading. The tool does not
  bypass login, paywalls, or DRM.
- Anonymous share browsing may be rate limited by UC.

## Disclaimer

Use it for content you have the right to download, and respect UC Drive's
terms of service and copyright law. The authors are not responsible for misuse.

## License

MIT
