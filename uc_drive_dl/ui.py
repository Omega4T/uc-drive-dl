"""Terminal pickers: curses browser, rich/numbered menu, prompts."""
from __future__ import annotations

import sys

try:
    from rich.console import Console
    from rich.markup import escape
    from rich.progress import (BarColumn, DownloadColumn, Progress,
                               TimeElapsedColumn, TransferSpeedColumn)
    from rich.prompt import Prompt
    from rich.table import Table
    RICH = True
except ImportError:
    RICH = False


def ask(prompt: str, default: str = "") -> str:
    """EOF-safe prompt: piped stdin must never spin in an ask-loop."""
    try:
        return input(prompt).strip()
    except EOFError:
        print()
        return default


def parse_selection(sel: str, n: int) -> list[int]:
    """'1,3,5-8' -> [1,3,5,6,7,8]; empty -> all; ignores out-of-range."""
    if not sel.strip():
        return list(range(1, n + 1))
    out: set[int] = set()
    for part in sel.replace(" ", "").split(","):
        if not part:
            continue
        try:
            if "-" in part:
                a, b = part.split("-", 1)
                out.update(range(int(a), int(b) + 1))
            else:
                out.add(int(part))
        except ValueError:
            continue
    return [i for i in sorted(out) if 1 <= i <= n]


def fmt_size(n: int) -> str:
    if n >= 1 << 30:
        return f"{n / (1 << 30):.2f} GB"
    return f"{n / 1048576:.1f} MB"


def tui_pick(rows: list[dict]) -> list[dict] | None:
    """Full-screen curses browser. Returns selected rows, or None when no TTY."""
    try:
        import curses
    except ImportError:
        return None
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        return None

    def descendants(path: list[str]) -> list[dict]:
        pref = tuple(path)
        return [r for r in rows
                if not r["dir"] and tuple(r["path"][:len(pref)]) == pref]

    def _run(scr):
        curses.curs_set(0)
        scr.keypad(True)
        colors = curses.has_colors()
        if colors:
            curses.start_color()
            try:
                curses.use_default_colors()
            except curses.error:
                pass
            curses.init_pair(1, curses.COLOR_CYAN, -1)
            curses.init_pair(2, curses.COLOR_GREEN, -1)
            curses.init_pair(3, curses.COLOR_YELLOW, -1)
            curses.init_pair(4, curses.COLOR_BLACK, curses.COLOR_CYAN)

        def cp(n: int, extra: int = 0) -> int:
            return (curses.color_pair(n) if colors else 0) | extra

        def put(y: int, x: int, text: str, attr: int = 0, width: int | None = None) -> None:
            h, w = scr.getmaxyx()
            if y < 0 or y >= h or x >= w:
                return
            maxn = width if width is not None else w - 1 - x
            try:
                scr.addnstr(y, x, text, max(0, maxn), attr)
            except curses.error:
                pass

        cur: list[str] = []
        cursor = offset = 0
        selected: dict[str, dict] = {}
        query = ""
        searching = False

        def fuzzy(name: str) -> bool:
            if not query:
                return True
            low, pos = name.lower(), 0
            for ch in query.lower():
                pos = low.find(ch, pos)
                if pos < 0:
                    return False
                pos += 1
            return True

        while True:
            children = [r for r in rows if list(r["path"]) == cur and fuzzy(r["name"])]
            h, w = scr.getmaxyx()
            scr.erase()

            path = "/" + "/".join(cur) if cur else "/"
            put(0, 0, f" UC Drive Downloader  {path}".ljust(w - 1), cp(4, curses.A_BOLD), w - 1)
            sel_mb = sum(r["size"] for r in selected.values()) / 1048576
            status = f" {len(selected)} dipilih · {sel_mb:.1f} MB"
            if query:
                status += f"   filter: {query}"
            put(1, 0, status, cp(2) if selected else curses.A_DIM)
            put(2, 0, "─" * (w - 1), curses.A_DIM)

            top, bottom = 3, h - 3
            max_rows = max(1, bottom - top)
            if children:
                cursor = max(0, min(cursor, len(children) - 1))
            else:
                cursor = 0
            if cursor < offset:
                offset = cursor
            if cursor >= offset + max_rows:
                offset = cursor - max_rows + 1

            if not children:
                put(top, 2, "(kosong)" if not query else "(tidak ada yang cocok)", curses.A_DIM)
            for i, r in enumerate(children[offset:offset + max_rows]):
                idx = offset + i
                if r["dir"]:
                    sub = descendants(r["path"] + [r["name"]])
                    n = sum(1 for x in sub if x["fid"] in selected)
                    mark = "[x]" if sub and n == len(sub) else ("[-]" if n else "[ ]")
                    label, right = f" {mark}  {r['name']}/", f"{len(sub)} file"
                else:
                    mark = "[x]" if r["fid"] in selected else "[ ]"
                    label, right = f" {mark}  {r['name']}", fmt_size(r["size"])
                attr = curses.A_REVERSE if idx == cursor else 0
                if r["dir"] and idx != cursor:
                    attr |= cp(1)
                line = label
                pad = w - 2 - len(right)
                if pad > len(line):
                    line += " " * (pad - len(line)) + right
                put(top + i, 0, line.ljust(w - 1), attr, w - 1)

            put(h - 3, 0, "─" * (w - 1), curses.A_DIM)
            put(h - 2, 0, " ↑↓ gerak · Enter buka · ←/Backspace naik · Space centang · "
                           "a semua · / cari · d download · q keluar", curses.A_DIM)
            if searching:
                put(h - 1, 0, f" cari: {query}█", cp(3))
            else:
                put(h - 1, 0, f" {path}", curses.A_DIM)
            scr.refresh()

            key = scr.get_wch()

            if searching and isinstance(key, str):
                if key in ("\n", "\r"):
                    searching = False
                elif key == "\x1b":
                    searching, query = False, ""
                    cursor = offset = 0
                elif key in ("\x7f", "\b"):
                    query = query[:-1]
                    cursor = offset = 0
                elif key.isprintable():
                    query += key
                    cursor = offset = 0
                continue

            if key in (curses.KEY_UP, "k"):
                cursor = max(0, cursor - 1)
            elif key in (curses.KEY_DOWN, "j"):
                cursor = min(max(0, len(children) - 1), cursor + 1)
            elif key in ("\n", "\r", curses.KEY_ENTER):
                if children and children[cursor]["dir"]:
                    cur = children[cursor]["path"] + [children[cursor]["name"]]
                    cursor = offset = 0
                    query = ""
            elif key in (curses.KEY_LEFT, curses.KEY_BACKSPACE, "\x7f", "\b", "h"):
                if cur:
                    cur = cur[:-1]
                    cursor = offset = 0
                    query = ""
            elif key == " ":
                if children:
                    r = children[cursor]
                    if r["dir"]:
                        sub = descendants(r["path"] + [r["name"]])
                        if sub and all(x["fid"] in selected for x in sub):
                            for x in sub:
                                selected.pop(x["fid"], None)
                        else:
                            for x in sub:
                                selected[x["fid"]] = x
                    elif r["fid"] in selected:
                        selected.pop(r["fid"])
                    else:
                        selected[r["fid"]] = r
            elif key == "a":
                sub = descendants(cur)
                if sub and all(x["fid"] in selected for x in sub):
                    for x in sub:
                        selected.pop(x["fid"], None)
                else:
                    for x in sub:
                        selected[x["fid"]] = x
            elif key == "/":
                searching = True
                query = ""
                cursor = offset = 0
            elif key == "d":
                if selected:
                    return list(selected.values())
            elif key in ("q", "\x1b"):
                return None
            elif key == curses.KEY_RESIZE:
                offset = 0

    picked = curses.wrapper(_run)
    if picked is None:
        sys.exit("dibatalkan")
    return picked


def interactive_pick(rows: list[dict], use_tui: bool = False) -> list[dict]:
    """Numbered menu: pick files by index, or a folder index to take all of it."""
    if use_tui:
        tui = tui_pick(rows)
        if tui is not None:
            return tui
    if RICH and sys.stdin.isatty():
        console = Console()
        table = Table(title="Isi Share", title_style="bold cyan", header_style="bold",
                      padding=(0, 1))
        table.add_column("#", justify="right", style="dim")
        table.add_column("Tipe", style="magenta")
        table.add_column("Nama")
        table.add_column("Ukuran", justify="right", style="green")
        for i, r in enumerate(rows, 1):
            indent = "  " * len(r["path"])
            if r["dir"]:
                table.add_row(str(i), "DIR", escape(f"{indent}{r['name']}/"), "")
            else:
                table.add_row(str(i), "FILE", escape(f"{indent}{r['name']}"),
                              fmt_size(r["size"]))
        console.print(table)
        sel = Prompt.ask("[bold]Pilih nomor[/] [dim](1,3,5-8; folder=isi semua; kosong=semua)[/]",
                         default="")
    else:
        print("\nDaftar isi share:")
        for i, r in enumerate(rows, 1):
            indent = "  " * len(r["path"])
            if r["dir"]:
                print(f"  [{i:>3}] {indent}DIR  {r['name']}/")
            else:
                print(f"  [{i:>3}] {indent}FILE {r['name']}  ({fmt_size(r['size'])})")
        sel = ask("\nPilih nomor (contoh 1,3,5-8; folder otomatis ambil semua isinya; kosong=semua): ")

    index = {i: r for i, r in enumerate(rows, 1)}
    picked: list[dict] = []
    for i in parse_selection(sel, len(rows)):
        r = index[i]
        if r["dir"]:
            pref = r["path"] + [r["name"]]
            picked += [x for x in rows
                       if not x["dir"] and x["path"][:len(pref)] == pref]
        else:
            picked.append(r)

    seen, uniq = set(), []
    for r in picked:
        if r["fid"] in seen:
            continue
        seen.add(r["fid"])
        uniq.append(r)
    return uniq

