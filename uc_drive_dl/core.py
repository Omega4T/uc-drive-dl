"""UC Drive HTTP API client: share listing, save-to-drive, signed download urls."""
from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

import requests

API = "https://m-intldrive.ucweb.com"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
Q = "ve=&fve=1.8.8&pr=UCBrowser&fr=pc&cc=&sys=darwin&ut=&ch=&pc="

# cookies are looked up here when --cookies is omitted (keep the file private)
DEFAULT_COOKIES = [
    "~/.config/uc_drive_dl/cookies.txt",
    "./cookies.txt",
    "~/.uc_cookies.txt",
]


# ------------------------------------------------------------------ cookies
def load_cookies(path: str) -> list[dict]:
    try:
        raw = Path(path).read_text(encoding="utf-8", errors="replace").strip()
    except OSError as e:
        sys.exit(f"cannot read cookies file {path}: {e.strerror}")
    if raw.lstrip().startswith("["):
        data = json.loads(raw)
        return [{"name": c["name"], "value": c["value"],
                 "domain": c.get("domain", ".ucweb.com"),
                 "path": c.get("path", "/"),
                 "expires": float(c.get("expires", -1)) if str(c.get("expires", "-1")).replace(".", "").isdigit() else -1,
                 "httpOnly": bool(c.get("httpOnly", False)),
                 "secure": bool(c.get("secure", True))} for c in data]

    out = []
    for line in raw.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        p = line.split("\t")
        if len(p) < 4:
            continue
        if len(p) >= 7 and p[1].upper() in ("TRUE", "FALSE"):
            # standard Netscape: domain, flag, path, secure, expires, name, value
            domain, _, cpath, _, expires, name, value = p[:7]
        else:
            # common extension export: name, value, domain, path[, expires]
            name, value, domain, cpath = p[0], p[1], p[2], p[3]
            expires = p[4] if len(p) > 4 else -1
        try:
            exp = float(expires)
        except (TypeError, ValueError):
            exp = -1
        out.append({"name": name, "value": value, "domain": domain, "path": cpath,
                    "expires": exp, "httpOnly": False, "secure": True})
    return out


def cookie_header(cookies: list[dict]) -> str:
    seen, parts = set(), []
    for c in cookies:
        if c["name"] in seen:
            continue
        seen.add(c["name"])
        parts.append(f'{c["name"]}={c["value"]}')
    return "; ".join(parts)


# ----------------------------------------------------------------------------- listing


# ------------------------------------------------------------------ share listing
def parse_pwd_id(url: str) -> str:
    m = re.search(r"/(?:s|share)/([0-9a-zA-Z]{8,})", url)
    if not m:
        m = re.search(r"pwd_id=([0-9a-zA-Z]{8,})", url)
    if not m:
        sys.exit(f"cannot find share id in {url}")
    return m.group(1)


class ShareClient:
    def __init__(self, cookies: list[dict], pwd_id: str):
        self.pwd_id = pwd_id
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": UA, "Origin": "https://drive.ucweb.com",
                               "Referer": "https://drive.ucweb.com/"})
        if cookies:
            self.s.headers["Cookie"] = cookie_header(cookies)
        self.stoken: str | None = None

    def _detail(self, pdir_fid: str = "0", page: int = 1, size: int = 100) -> dict:
        body = {
            "pwd_id": self.pwd_id, "passcode": "", "pdir_fid": pdir_fid,
            "force": 0, "page": page, "size": size, "fetch_banner": 1,
            "fetch_share": 1, "fetch_total": 1, "sort": "",
            "banner_platform": "others", "web_platform": "pc",
            "fetch_error_background": 1, "fetch_follow_status": 1, "ip_limit": "",
        }
        if self.stoken:
            body["stoken"] = self.stoken
        r = self.s.post(f"{API}/1/clouddrive/share/sharepage/v2/detail?{Q}",
                        json=body, timeout=30)
        r.raise_for_status()
        d = r.json()
        if d.get("status") != 200:
            raise RuntimeError(f"detail failed: {d.get('code')} {d.get('message')}")
        ti = d["data"].get("token_info") or {}
        if ti.get("stoken"):
            self.stoken = ti["stoken"]
        return d["data"]

    def root(self) -> dict:
        return self._detail("0")

    def list_dir(self, pdir_fid: str) -> list[dict]:
        out, page = [], 1
        while True:
            d = self._detail(pdir_fid, page=page, size=100)
            lst = (d.get("detail_info") or {}).get("list") or []
            out.extend(lst)
            total = ((d.get("metadata") or {}).get("detail_meta") or {}).get("_total") or len(out)
            if len(out) >= total or not lst:
                break
            page += 1
        return out

    def tree(self) -> list[dict]:
        """Flatten share into [{'path': [...], 'name', 'fid', 'size', 'dir'}]."""
        rows: list[dict] = []

        def walk(fid: str, prefix: list[str]):
            for f in self.list_dir(fid):
                item = {"name": f["file_name"], "fid": f["fid"],
                        "size": int(f.get("size") or 0), "dir": bool(f.get("dir")),
                        "token": f.get("share_fid_token"), "path": prefix}
                rows.append(item)
                if item["dir"]:
                    walk(f["fid"], prefix + [item["name"]])

        walk("0", [])
        return rows


# ----------------------------------------------------------------------------- own drive (HTTP)


# ------------------------------------------------------------------ own drive
class DriveClient:
    """Own-drive API: plaintext JSON as long as X-U-Req-Res-Encoding: no is sent."""

    def __init__(self, cookies: list[dict]):
        self.s = requests.Session()
        self.s.headers.update({"User-Agent": UA, "Origin": "https://drive.ucweb.com",
                               "Referer": "https://drive.ucweb.com/",
                               "X-U-Req-Res-Encoding": "no",
                               "Content-Type": "application/json"})
        if cookies:
            self.s.headers["Cookie"] = cookie_header(cookies)

    def _get(self, path: str, params: dict) -> dict:
        r = self.s.get(f"{API}{path}?{Q}", params=params, timeout=30)
        d = r.json()
        if d.get("status") != 200:
            raise RuntimeError(f"{path} failed: {d.get('code')} {d.get('message')}")
        return d.get("data") or {}

    def _post(self, path: str, body: dict) -> dict:
        r = self.s.post(f"{API}{path}?{Q}", json=body, timeout=30)
        d = r.json()
        if d.get("status") != 200:
            raise RuntimeError(f"{path} failed: {d.get('code')} {d.get('message')}")
        return d.get("data") or {}

    def list_dir(self, pdir_fid: str = "0") -> list[dict]:
        out, page = [], 1
        while True:
            d = self._get("/1/clouddrive/file/sort",
                          {"pdir_fid": pdir_fid, "force": 0, "page": page, "size": 100,
                           "fetch_total": 1, "sort": "file_type:asc,updated_at:desc"})
            lst = d.get("list") or []
            out.extend(lst)
            total = d.get("_total") or len(out)
            if len(out) >= total or not lst:
                break
            page += 1
        return out

    def find_path(self, parts: list[str]) -> str | None:
        """Exact-name walk from root; intermediate parts must be dirs, the last may be a file."""
        cur = "0"
        for i, name in enumerate(parts):
            last = i == len(parts) - 1
            hit = next((x for x in self.list_dir(cur)
                        if x.get("file_name") == name and (last or x.get("dir"))), None)
            if hit is None:
                return None
            cur = hit["fid"]
        return cur

    def save_share_file(self, pwd_id: str, stoken: str | None, fid: str,
                        token: str | None, to_pdir_fid: str = "0") -> list[str]:
        body = {"pwd_id": pwd_id, "stoken": stoken,
                "fid_list": [fid], "fid_token_list": [token],
                "to_pdir_fid": to_pdir_fid, "pdir_fid": to_pdir_fid, "scene": "link"}
        tid = self._post("/1/clouddrive/share/sharepage/save", body).get("task_id")
        for i in range(60):
            t = self._get("/1/clouddrive/task", {"task_id": tid, "retry_index": i})
            status = t.get("status")
            if status == 2:
                return ((t.get("save_as") or {}).get("save_as_top_fids") or [])
            if status == 3:
                raise RuntimeError("save task failed")
            time.sleep(1)
        raise RuntimeError("save task timeout")

    def download_meta(self, fids: list[str]) -> dict[str, dict]:
        items = self._post("/1/clouddrive/file/download", {"fids": fids}) or []
        return {it.get("fid"): it for it in items if it.get("fid")}


def resolve_http(cli: ShareClient, drive: DriveClient, targets: list[dict],
                 do_save: bool) -> list[tuple[dict, str]]:
    """Save (or locate) each share file in the own drive, then fetch its signed url."""
    pairs: list[tuple[dict, str]] = []
    for t in targets:
        print(f"[*] {t['name']}  ({t['size']/1048576:.1f} MB)", flush=True)
        try:
            if do_save:
                tops = drive.save_share_file(cli.pwd_id, cli.stoken, t["fid"], t["token"])
                if not tops:
                    print("    ! save returned no fid", flush=True)
                    continue
                fid = tops[0]
            else:
                fid = drive.find_path(t["path"] + [t["name"]])
                if not fid:
                    print(f"    ! not found in drive: {t['path'] + [t['name']]}", flush=True)
                    continue
            pairs.append((t, fid))
        except Exception as e:
            print(f"    ! {type(e).__name__}: {e}", flush=True)

    if not pairs:
        return []
    metas = drive.download_meta([fid for _, fid in pairs])
    out = []
    for t, fid in pairs:
        m = metas.get(fid) or {}
        url = m.get("download_url")
        if url:
            out.append((t, url))
            print("    + url ok (http)", flush=True)
        else:
            print("    ! no download_url in response", flush=True)
    return out


# ----------------------------------------------------------------------------- browser


# ------------------------------------------------------------------ download
def fetch(url: str, dest: Path, expect: int = 0, on_progress=None) -> bool:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and (not expect or dest.stat().st_size == expect):
        print(f"    = already complete: {dest.name}", flush=True)
        return True
    part = dest.with_suffix(dest.suffix + ".part")
    have = part.stat().st_size if part.exists() else 0
    if expect and have == expect and dest.exists() is False:
        part.rename(dest)
        return True

    headers = {"User-Agent": UA}
    if have:
        headers["Range"] = f"bytes={have}-"
    with requests.get(url, headers=headers, stream=True, timeout=60) as r:
        if have and r.status_code == 416:
            # 416 means the server refuses the range (cap or stale url), NOT success.
            if expect and have == expect:
                part.rename(dest)
                return True
            print(f"    ! HTTP 416 at {have} bytes (expected {expect or '?'}) — keeping .part",
                  flush=True)
            return False
        if r.status_code not in (200, 206):
            print(f"    ! HTTP {r.status_code} for {dest.name}", flush=True)
            return False
        mode = "ab" if (have and r.status_code == 206) else "wb"
        if mode == "wb":
            have = 0
        total = expect or int(r.headers.get("Content-Length") or 0)
        with open(part, mode) as fh:
            done = have
            last = time.time()
            for chunk in r.iter_content(1 << 20):
                if not chunk:
                    continue
                fh.write(chunk)
                done += len(chunk)
                if on_progress is not None:
                    on_progress(done, total)
                elif time.time() - last > 2 and sys.stdout.isatty():
                    pct = (done / total * 100) if total else 0
                    print(f"\r    {done/1048576:8.1f}/{total/1048576:.1f} MB  {pct:5.1f}%",
                          end="", flush=True)
                    last = time.time()
        if on_progress is None and sys.stdout.isatty():
            print(f"\r    {done/1048576:8.1f}/{total/1048576:.1f} MB   done", flush=True)

    size = part.stat().st_size
    if expect and size != expect:
        print(f"    ! size mismatch {size} != {expect}", flush=True)
        return False
    part.rename(dest)
    return True


def safe_name(parts: list[str], name: str) -> Path:
    clean = [re.sub(r'[\\/:*?"<>|]+', "_", p).strip() for p in parts + [name]]
    clean = [c for c in clean if c]
    return Path(*clean) if clean else Path("video")


# ----------------------------------------------------------------------------- main

