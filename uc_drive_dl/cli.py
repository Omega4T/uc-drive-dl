"""Command line entry point."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

try:
    from rich.console import Console
    from rich.markup import escape
    from rich.progress import (BarColumn, DownloadColumn, Progress,
                               TimeElapsedColumn, TransferSpeedColumn)
    from rich.table import Table
    RICH = True
except ImportError:
    RICH = False

from .browser import run_browser
from .core import (DEFAULT_COOKIES, DriveClient, ShareClient, fetch,
                   load_cookies, parse_pwd_id, resolve_http, safe_name)
from .ui import ask, fmt_size, interactive_pick


def main():
    ap = argparse.ArgumentParser(description="Download original files from a UC Drive share link.")
    ap.add_argument("url", nargs="?", help="share URL, e.g. https://drive.ucweb.com/s/xxxxxxxx "
                                          "(omit for interactive mode)")
    ap.add_argument("-o", "--out", default="~/Downloads/uc_download", help="output directory")
    ap.add_argument("--cookies", help="Netscape cookies.txt or JSON cookie array")
    ap.add_argument("--list", action="store_true", help="list files only")
    ap.add_argument("--only", help="only files whose name contains this substring (skips menu)")
    ap.add_argument("-i", "--interactive", action="store_true", help="force the selection menu")
    ap.add_argument("--tui", action="store_true",
                    help="full-screen curses picker instead of the numbered menu")
    ap.add_argument("--no-save", action="store_true",
                    help="skip the save step (files already copied into your drive)")
    ap.add_argument("--browser", action="store_true",
                    help="fallback: capture urls with a headless browser instead of pure HTTP")
    args = ap.parse_args()

    share_url = args.url
    if not share_url:
        share_url = ask("Share link UC Drive: ")
        if not share_url:
            sys.exit("no share link given")

    interactive = args.interactive or (args.url is None and args.only is None)

    pwd_id = parse_pwd_id(share_url)
    cookies = load_cookies(args.cookies) if args.cookies else []
    if not cookies:
        for cand in DEFAULT_COOKIES:
            p = Path(cand).expanduser()
            if p.is_file():
                cookies = load_cookies(str(p))
                print(f"[*] cookies: {p}")
                break
    cli = ShareClient(cookies, pwd_id)

    print(f"[*] share id {pwd_id}")
    cli.root()
    rows = cli.tree()

    files = [r for r in rows if not r["dir"]]
    total = sum(r["size"] for r in files)
    print(f"[*] {len(files)} file(s), {total/1048576:.1f} MB total\n")
    if args.list or args.only or not interactive:
        for r in rows:
            kind = "DIR " if r["dir"] else "FILE"
            indent = "  " * len(r["path"])
            print(f"  {indent}{kind} {r['name']}  ({r['size']/1048576:.1f} MB)"
                  if not r["dir"] else f"  {indent}{kind} {r['name']}/")

    if args.list:
        return

    if args.only:
        picked = [r for r in files if args.only.lower() in r["name"].lower()]
    elif interactive:
        picked = interactive_pick(rows, args.tui)
    else:
        picked = files

    if not picked:
        sys.exit("nothing to download")

    if not cookies and interactive:
        path = ask("\nCookies file (netscape/json) untuk download: ")
        if path:
            cookies = load_cookies(path)
    if not cookies:
        sys.exit("\nlogin cookies required to download (use --cookies).")

    mode = "batch"
    if interactive:
        print("\nMode download:")
        print("  1) satu per satu (konfirmasi tiap file)")
        print("  2) batch (semua sekaligus)")
        mode = "one" if (ask("Pilih [1/2] (default 2): ", "2") or "2") == "1" else "batch"

    sel_mb = sum(r["size"] for r in picked) / 1048576
    print(f"\n[*] {len(picked)} file dipilih ({sel_mb:.1f} MB)")

    outdir = Path(args.out).expanduser()
    if args.browser:
        pairs = run_browser(cookies, pwd_id, picked, not args.no_save)
    else:
        pairs = resolve_http(cli, DriveClient(cookies), picked, not args.no_save)
    if not pairs:
        sys.exit("\nno download URLs captured — is the session still logged in?")

    print(f"\n[*] downloading {len(pairs)} file(s) -> {outdir}  [{mode}]")
    jobs: list[tuple[dict, str, Path]] = []
    skip = 0
    for row, url in pairs:
        dest = outdir / safe_name(row["path"], row["name"])
        if mode == "one":
            ans = ask(f"\n[*] {dest.name} ({fmt_size(row['size'])}) download? [y/N/q] ",
                      "n").lower()
            if ans == "q":
                break
            if ans not in ("y", "ya", "yes"):
                skip += 1
                continue
        jobs.append((row, url, dest))

    ok = fail = 0
    results: list[tuple[str, str, str]] = []
    use_rich = RICH and sys.stdout.isatty()
    progress = None
    if use_rich and jobs:
        progress = Progress(TextColumn("[bold cyan]{task.fields[fname]}"),
                            BarColumn(), DownloadColumn(), TransferSpeedColumn(),
                            TimeElapsedColumn(), transient=True)
        progress.start()
    for row, url, dest in jobs:
        dest.parent.mkdir(parents=True, exist_ok=True)
        if progress:
            tid = progress.add_task("dl", total=row["size"] or None,
                                    fname=dest.name[:36])
            cb = lambda d, t, tid=tid: progress.update(tid, completed=d,
                                                      total=t or None)
            good = fetch(url, dest, row["size"], on_progress=cb)
            progress.remove_task(tid)
        else:
            print(f"[*] {dest}")
            good = fetch(url, dest, row["size"])
        ok += 1 if good else 0
        fail += 0 if good else 1
        results.append((dest.name, fmt_size(row["size"]), "OK" if good else "FAILED"))
    if progress:
        progress.stop()

    if RICH and sys.stdout.isatty() and results:
        t = Table(title="Hasil Download", title_style="bold cyan", header_style="bold")
        t.add_column("File")
        t.add_column("Ukuran", justify="right")
        t.add_column("Status")
        for name, size, st in results:
            t.add_row(escape(name), size, f"[green]{st}[/]" if st == "OK"
                      else f"[red]{st}[/]")
        Console().print(t)
        Console().print(f"[bold]{ok} ok, {fail} failed, {skip} skipped[/] -> {outdir}")
    else:
        print(f"\n[*] done: {ok} ok, {fail} failed, {skip} skipped -> {outdir}")


if __name__ == "__main__":
    main()


if __name__ == "__main__":
    main()
