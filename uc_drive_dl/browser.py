"""Optional headless-browser fallback for capturing download urls."""
from __future__ import annotations

import sys
import time

import requests

from .core import UA


def run_browser(cookies: list[dict], pwd_id: str, targets: list[dict],
                do_save: bool) -> list[tuple[dict, str]]:
    """Returns [(row, oss_url)] captured from the real download flow."""
    from patchright.sync_api import sync_playwright

    share_url = f"https://drive.ucweb.com/s/{pwd_id}"
    if not targets:
        sys.exit("no matching files in share")

    results: list[tuple[dict, str]] = []
    captured: list[str] = []

    with sync_playwright() as pw:
        browser = pw.chromium.launch(
            channel="chromium", headless=True,
            args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu",
                  "--enable-unsafe-swiftshader"])
        ctx = browser.new_context(user_agent=UA, viewport={"width": 1600, "height": 1000},
                                  accept_downloads=True)
        ctx.add_cookies(cookies)

        def on_req(req):
            if "aliyuncs.com" not in req.url:
                return
            if "OSSAccessKeyId" not in req.url:
                return
            if req.url not in captured:
                captured.append(req.url)

        ctx.on("request", on_req)
        page = ctx.new_page()
        page.set_default_timeout(30000)

        # --- 1. save share into own drive
        if do_save:
            print("[*] opening share page…", flush=True)
            page.goto(share_url, wait_until="domcontentloaded", timeout=90000)
            page.wait_for_timeout(5000)
            for sel in ["text=Transfer to UC", "text=Simpan ke UC", "text=Save to UC",
                        "text=保存到UC"]:
                try:
                    page.click(sel, timeout=8000)
                    print(f"[*] clicked '{sel.split('=')[-1]}'", flush=True)
                    break
                except Exception:
                    continue
            page.wait_for_timeout(3500)
            for sel in ["button:has-text('Confirm')", "button:has-text('Konfirmasi')",
                        "button:has-text('确定')", "text=Confirm"]:
                try:
                    page.click(sel, timeout=8000)
                    print("[*] clicked 'Confirm'", flush=True)
                    break
                except Exception:
                    continue
            page.wait_for_timeout(6000)

        # --- 2. own drive
        print("[*] opening drive…", flush=True)
        page.goto("https://drive.ucweb.com/", wait_until="domcontentloaded", timeout=90000)
        page.wait_for_selector("tr.ant-table-row", timeout=60000)
        page.wait_for_timeout(2500)

        def row_by_name(name: str):
            """Exact-match the name column (partial matching picks the wrong folder)."""
            rows_all = page.locator("tr.ant-table-row")
            for i in range(rows_all.count()):
                r = rows_all.nth(i)
                try:
                    if r.locator("td").nth(1).inner_text().strip() == name:
                        return r
                except Exception:
                    continue
            return None

        def open_folder(name: str) -> bool:
            r = row_by_name(name)
            if r is None:
                print(f"    ! folder '{name}' not found", flush=True)
                return False
            r.locator("td").nth(1).click()
            page.wait_for_timeout(3000)
            return True

        def go_root():
            page.goto("https://drive.ucweb.com/#/list/all", wait_until="domcontentloaded",
                      timeout=90000)
            page.wait_for_selector("tr.ant-table-row", timeout=60000)
            page.wait_for_timeout(2000)

        def current_fid() -> str:
            """Drive fid parsed from the hash: #/list/all/<fid>-<name>[/<fid>-<name>]"""
            h = page.url.split("#", 1)[-1]
            parts = [p for p in h.split("/") if p]
            if len(parts) >= 3:
                seg = parts[-1]
                return seg.split("-", 1)[0]
            return "0"

        fid_cache: dict[str, str] = {}
        drive_rows: list[dict] = []

        def drive_list(parent_fid: str) -> list[dict]:
            """Snapshot of the currently rendered folder listing."""
            nonlocal drive_rows
            drive_rows = []
            rows_all = page.locator("tr.ant-table-row")
            for i in range(rows_all.count()):
                r = rows_all.nth(i)
                try:
                    name = r.locator("td").nth(1).inner_text().strip()
                    kind = r.locator("td").nth(3).inner_text().strip()
                except Exception:
                    continue
                fid = None
                try:
                    fid = r.get_attribute("data-row-key")
                except Exception:
                    pass
                drive_rows.append({"name": name, "dir": kind.lower().startswith("folder"),
                                   "fid": fid, "_parent": parent_fid})
            return drive_rows

        def goto_fid(fid: str) -> bool:
            """Navigate straight into a folder by fid — immune to duplicate names."""
            page.goto(f"https://drive.ucweb.com/#/list/all/{fid}",
                      wait_until="domcontentloaded", timeout=90000)
            try:
                page.wait_for_selector("tr.ant-table-row", timeout=25000)
            except Exception:
                return False
            page.wait_for_timeout(1500)
            return current_fid() == fid

        def hard_reload() -> None:
            """Hash-only URL changes do not reload the SPA; force a clean state."""
            try:
                page.reload(wait_until="domcontentloaded", timeout=90000)
                page.wait_for_selector("tr.ant-table-row", timeout=40000)
                page.wait_for_timeout(1500)
            except Exception:
                pass

        def resolve_path(path_parts: list[str]) -> str | None:
            """Walk root -> target folder, navigating level by level. Returns folder fid."""
            key = "/".join(path_parts)
            if key in fid_cache:
                return fid_cache[key]

            def find_dir(parent: str, name: str):
                drive_list(parent)
                return next((r for r in drive_rows
                             if r["dir"] and r["name"] == name), None)

            go_root()
            cur = "0"
            for depth, name in enumerate(path_parts):
                hit = find_dir(cur, name)
                if hit is None:
                    return None
                cur = hit["fid"]
                fid_cache["/".join(path_parts[:depth + 1])] = cur
                if depth + 1 < len(path_parts) and not goto_fid(cur):
                    return None
            return cur

        def dismiss_modals():
            """The >100MB guide modal blocks every later click — always clear it."""
            try:
                page.evaluate("""() => {
                  document.querySelectorAll('.h5-download-guide-modal, .ant-modal-mask, .ant-modal-wrap')
                    .forEach(el => el.remove());
                }""")
                page.wait_for_timeout(300)
            except Exception:
                pass
            for sel in [".ant-modal-close", "button:has-text('Got it')", "text=Tutup"]:
                try:
                    if page.locator(sel).count():
                        page.locator(sel).first.click(timeout=1200)
                        page.wait_for_timeout(300)
                except Exception:
                    continue

        def probe_size(url: str) -> int:
            """Total byte size behind a signed OSS url (0 if unreachable)."""
            try:
                r = requests.get(url, headers={"User-Agent": UA, "Referer": "https://drive.ucweb.com/",
                                               "Range": "bytes=0-1"}, timeout=20, stream=True)
                cr = r.headers.get("Content-Range")
                r.close()
                if cr and "/" in cr:
                    return int(cr.rsplit("/", 1)[1])
            except Exception:
                pass
            return 0

        def pick_url(want: int) -> str | None:
            """Pick the captured url whose real size matches the listing size."""
            best = None
            for u in captured:
                n = probe_size(u)
                if want and n == want:
                    return u
                if best is None and n:
                    best = u
            # fall back to any url if nothing matched exactly
            return best or (captured[0] if captured else None)

        for t in targets:
            print(f"[*] {t['name']}  ({t['size']/1048576:.1f} MB)", flush=True)
            try:
                parent_fid = "0" if not t["path"] else resolve_path(t["path"])
                if parent_fid is None:
                    print(f"    ! folder path not found: {t['path']}", flush=True)
                    continue
                if not goto_fid(parent_fid):
                    print("    ! cannot enter folder", flush=True)
                    continue
                drive_list(parent_fid)
                row_name = next((r for r in drive_rows if r["name"] == t["name"]), None)
                if row_name is None:
                    print(f"    ! row not found for {t['name']}", flush=True)
                    continue
                idx = drive_rows.index(row_name)
                row = page.locator("tr.ant-table-row").nth(idx)

                captured.clear()
                dismiss_modals()
                # --- attempt 1: toolbar Download (works for files <= 100 MB)
                try:
                    row.locator("td").nth(1).click(timeout=10000)
                except Exception:
                    dismiss_modals()
                    hard_reload()
                    goto_fid(parent_fid)
                    drive_list(parent_fid)
                    row = page.locator("tr.ant-table-row").nth(idx)
                    row.locator("td").nth(1).click(timeout=10000)
                page.wait_for_timeout(1200)
                clicked = False
                for sel in ["button:has-text('Download')", "text=Download"]:
                    try:
                        page.click(sel, timeout=6000)
                        clicked = True
                        break
                    except Exception:
                        continue
                if clicked:
                    deadline = time.time() + 25
                    while time.time() < deadline and not captured:
                        page.wait_for_timeout(800)

                # --- attempt 2: open the preview player, which streams from the same OSS object
                if not captured:
                    dismiss_modals()
                    page.wait_for_timeout(600)
                    row = page.locator("tr.ant-table-row").nth(idx)
                    try:
                        row.locator("td").nth(1).click(timeout=8000)
                    except Exception:
                        dismiss_modals()
                        row.locator("td").nth(1).click(timeout=8000)
                    deadline = time.time() + 30
                    while time.time() < deadline and not captured:
                        page.wait_for_timeout(800)

                if not captured:
                    print("    ! no OSS url captured", flush=True)
                    continue

                url = pick_url(t["size"])
                if url:
                    results.append((t, url))
                    print(f"    + url ok ({len(captured)} captured)", flush=True)
                else:
                    print("    ! captured url unusable", flush=True)

                try:
                    page.keyboard.press("Escape")
                except Exception:
                    pass
                page.wait_for_timeout(800)
            except Exception as e:
                print(f"    ! {type(e).__name__}: {e}", flush=True)

        browser.close()

    return results


# ----------------------------------------------------------------------------- download

