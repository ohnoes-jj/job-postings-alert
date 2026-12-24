#!/usr/bin/env python3
"""삼성전자·SK하이닉스 채용공고 매일 확인 → A 웹훅 루틴(sk-github-actions)으로 결과 전송.

- 삼성전자: 삼성커리어스 POST https://www.samsungcareers.com/hr/list.data (HTML 조각)
  회사명이 '삼성전자 DX부문' / '삼성전자 DS부문' (또는 '삼성전자')인 공고만 남긴다. 삼성전자판매 등 다른 계열사는 제외.
- SK하이닉스: SK채용 POST https://www.skcareers.com/Recruit/GetRecruitList (JSON), corpCode=10004 (SK하이닉스).
  10018 은 SK주식회사(AX) 이므로 쓰지 않는다. 결과의 corpName 이 SK하이닉스인지 한 번 더 확인한다.
- 상태: seen.json (저장소에 커밋). 최초 실행은 현재 공고를 기준선으로 저장하고 payload 의 current_postings 로 보여 준다.
- 새 공고가 0건이어도 매일 웹훅을 1회 호출한다.
"""
import argparse
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from http.cookiejar import CookieJar

KST = timezone(timedelta(hours=9))
STATE_FILE = os.environ.get("STATE_FILE", "seen.json")
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")

SAMSUNG_LIST = "https://www.samsungcareers.com/hr/list.data"
SAMSUNG_COMPANIES = {"삼성전자", "삼성전자 DX부문", "삼성전자 DS부문"}
SK_LIST = "https://www.skcareers.com/Recruit/GetRecruitList"
SK_LANG = "https://www.skcareers.com/Home/SetLanguage"
SK_HYNIX_CORP = "10004"


def now_kst() -> datetime:
    return datetime.now(KST)


def clean(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(s or "")).strip()


def request(opener, url, data=None, headers=None, timeout=30, retries=3) -> bytes:
    h = {"User-Agent": UA}
    if headers:
        h.update(headers)
    body = None
    if data is not None:
        body = urllib.parse.urlencode(data, doseq=True).encode("utf-8")
        h.setdefault("Content-Type", "application/x-www-form-urlencoded; charset=UTF-8")
    last = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, data=body, headers=h)
            with opener.open(req, timeout=timeout) as resp:
                if resp.status != 200:
                    raise RuntimeError("HTTP %s" % resp.status)
                return resp.read()
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(2 + 3 * i)
    raise RuntimeError("%s 요청 실패: %s" % (url, last))


# ---------------------------------------------------------------- 삼성전자
def fetch_samsung() -> tuple[list[dict], int]:
    opener = urllib.request.build_opener()
    out: dict[str, dict] = {}
    all_companies: set[str] = set()
    total_all = 0
    page, max_page = 1, 1
    while page <= max_page and page <= 50:
        raw = request(opener, SAMSUNG_LIST, data={
            "currentPageNo": page, "intNo": 0, "strVal": "", "strTxt": "", "strKey": "",
            "strType": "", "strOrderBy": "", "strEntity": "",
        }, headers={"Referer": "https://www.samsungcareers.com/hr/",
                    "X-Requested-With": "XMLHttpRequest"}).decode("utf-8", "replace")
        m = re.search(r'class="divCnt"[^>]*data-value="(\d+)"[^>]*data-max="(\d+)"', raw)
        if not m:
            raise RuntimeError("삼성커리어스 목록 형식이 바뀜(divCnt 없음)")
        total_all, max_page = int(m.group(1)), max(1, int(m.group(2)))
        blocks = re.findall(r"<li>(.*?)</li>", raw, re.S)
        if total_all > 0 and not blocks:
            raise RuntimeError("삼성커리어스 목록 항목을 읽지 못함")
        for b in blocks:
            comp = clean((re.search(r'class="company">(.*?)</p>', b, re.S) or [None, ""])[1])
            all_companies.add(comp)
            if comp not in SAMSUNG_COMPANIES:
                continue
            idm = re.search(r'<a href="[^"]*"\s+data-value="([\d,]+)"', b)
            if not idm:
                continue
            pid = idm.group(1).replace(",", "")
            title = clean((re.search(r'class="title">(.*?)</h3>', b, re.S) or [None, ""])[1])
            info = re.search(r'class="info">(.*?)</p>', b, re.S)
            spans = [clean(x) for x in re.findall(r"<span[^>]*>(.*?)</span>", info.group(1), re.S)] if info else []
            category = spans[0] if spans else ""
            period = clean((re.search(r'class="period">(.*?)</span>', b, re.S) or [None, ""])[1])
            deadline = period.split("~")[-1].strip() if period else ""
            flags = [clean(x) for x in re.findall(r'class="flag grey">(.*?)</span>', b, re.S)]
            out[pid] = {
                "company": comp, "id": pid, "title": title, "category": category,
                "deadline": deadline, "period": period, "jobs": flags,
                "url": "https://www.samsungcareers.com/hr/?no=%s" % pid,
            }
        page += 1
    # 안전장치: 회사명이 전혀 안 읽히면 구조 변경으로 본다
    if total_all > 0 and not all_companies - {""}:
        raise RuntimeError("삼성커리어스 회사명을 읽지 못함")
    return list(out.values()), total_all


# ---------------------------------------------------------------- SK하이닉스
def fetch_skhynix() -> tuple[list[dict], int]:
    jar = CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
    request(opener, "https://www.skcareers.com/Recruit")
    request(opener, SK_LANG, data={"culture": "ko-KR", "returnUrl": "http://www.skcareers.com/Recruit"})
    raw = request(opener, SK_LIST, data={
        "sort": "1", "searchText": "", "corpCode": SK_HYNIX_CORP, "jobRole": "",
        "recruitType": "", "workingType": "", "workingRegion": "",
    }, headers={"Referer": "https://www.skcareers.com/Recruit", "X-Requested-With": "XMLHttpRequest"})
    d = json.loads(raw.decode("utf-8"))
    if not d.get("success"):
        raise RuntimeError("SK채용 응답 success=false")
    items = d.get("list") or []
    out = []
    for x in items:
        corp = clean(x.get("corpName", ""))
        if corp.replace(" ", "") not in ("SK하이닉스", "SKhynix"):
            # 회사 필터가 먹지 않은 경우 다른 회사 공고가 섞이지 않게 제외
            continue
        nid = str(x.get("noticeID") or "")
        end = clean(x.get("end", ""))
        out.append({
            "company": "SK하이닉스", "id": nid, "title": clean(x.get("title", "")),
            "category": clean(x.get("recruitType", "")),
            "deadline": end, "period": (clean(x.get("start", "")) + " ~ " + end).strip(" ~"),
            "jobs": [clean(x.get("jobRole", ""))] if x.get("jobRole") else [],
            "working_type": clean(x.get("workingType", "")),
            "url": "https://www.skcareers.com/Recruit/Detail/%s" % nid if nid else "",
        })
    if items and not out:
        raise RuntimeError("SK하이닉스 회사 코드(10004) 결과가 SK하이닉스 공고가 아님")
    return out, len(out)


# ---------------------------------------------------------------- 상태
def load_state() -> dict:
    if not os.path.exists(STATE_FILE):
        return {"initialized": False, "seen": {}}
    with open(STATE_FILE, encoding="utf-8") as f:
        st = json.load(f)
    st.setdefault("initialized", bool(st.get("seen")))
    st.setdefault("seen", {})
    return st


def save_state(st: dict) -> None:
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=1, sort_keys=True)
        f.write("\n")


def key(company_group: str, p: dict) -> str:
    return "%s:%s" % (company_group, p["id"])


# ---------------------------------------------------------------- 웹훅
def post_webhook(payload: dict) -> None:
    url = os.environ.get("JOB_WEBHOOK_URL", "").strip()
    secret = os.environ.get("JOB_WEBHOOK_SECRET", "").strip()
    if not url:
        raise RuntimeError("JOB_WEBHOOK_URL 이 설정되지 않음")
    if not secret:
        raise RuntimeError("JOB_WEBHOOK_SECRET 이 설정되지 않음")
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {"Content-Type": "application/json", "Authorization": "Bearer " + secret}
    last = None
    for wait in [0, 3, 8, 15]:
        if wait:
            time.sleep(wait)
        try:
            req = urllib.request.Request(url, data=body, headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=30) as resp:
                if resp.status < 300:
                    print("웹훅 전송 완료 (HTTP %s)" % resp.status)
                    return
                last = "HTTP %s" % resp.status
        except urllib.error.HTTPError as e:
            last = "HTTP %s" % e.code
            if e.code < 500 and e.code != 429:
                break
        except Exception as e:  # noqa: BLE001
            last = type(e).__name__
        print("웹훅 전송 실패(%s)" % last)
    raise RuntimeError("웹훅 전송 실패: %s" % last)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="웹훅 전송·상태 저장 없이 결과만 출력")
    ap.add_argument("--no-webhook", action="store_true", help="웹훅 전송만 생략(상태는 저장)")
    args = ap.parse_args()

    now = now_kst()
    errors: list[str] = []
    groups: dict[str, list[dict]] = {}
    for g, fn, label in [("samsung", fetch_samsung, "삼성전자(삼성커리어스)"),
                         ("skhynix", fetch_skhynix, "SK하이닉스(SK채용)")]:
        try:
            groups[g], total = fn()
            print("%s: 진행 중 공고 %d건 (사이트 전체 %d건 중)" % (label, len(groups[g]), total))
            for p in groups[g]:
                print("  - [%s] %s | %s | 마감 %s | %s" % (p["company"], p["title"], p["category"], p["deadline"], p["url"]))
        except Exception as e:  # noqa: BLE001
            errors.append("%s 조회 실패: %s" % (label, e))
            print(errors[-1], file=sys.stderr)

    st = load_state()
    first_run = not st.get("initialized")
    current = []
    new_postings = []
    for g, items in groups.items():
        for p in items:
            q = dict(p)
            q["source"] = g
            current.append(q)
            if not first_run and key(g, p) not in st["seen"]:
                new_postings.append(q)

    active_count = {g: len(v) for g, v in groups.items()}
    active_count["total"] = sum(active_count.values())
    for g in ("samsung", "skhynix"):
        if g not in groups:
            active_count[g] = None

    payload = {
        "type": "job_postings_daily",
        "checked_at": now.strftime("%Y-%m-%d %H:%M KST"),
        "first_run": first_run,
        "new_postings": new_postings,
        "new_count": len(new_postings),
        "active_count": active_count,
        "current_postings": current,
        "errors": errors,
    }
    print(json.dumps({k: payload[k] for k in ("checked_at", "first_run", "new_count", "active_count", "errors")},
                     ensure_ascii=False))

    if args.dry_run:
        print("[dry-run] 보낼 내용:")
        print(json.dumps(payload, ensure_ascii=False, indent=1))
        return 0

    sent = True
    if not args.no_webhook:
        try:
            post_webhook(payload)
        except Exception as e:  # noqa: BLE001
            sent = False
            print(str(e), file=sys.stderr)

    if sent:
        # 전송에 성공했을 때만 기록 → 실패하면 다음 실행에서 다시 새 공고로 잡힘
        for g, items in groups.items():
            for p in items:
                st["seen"].setdefault(key(g, p), {
                    "first_seen": now.isoformat(timespec="seconds"),
                    "company": p["company"], "title": p["title"], "deadline": p["deadline"],
                })
        st["initialized"] = True if (groups or st.get("initialized")) else False
        st["last_checked_at"] = now.isoformat(timespec="seconds")
        st["last_active"] = {g: sorted(p["id"] for p in v) for g, v in groups.items()}
        save_state(st)
    if not sent:
        return 1
    return 0 if not errors else 0  # 사이트 오류는 errors 로 전달하므로 워크플로는 계속 진행


if __name__ == "__main__":
    sys.exit(main())
