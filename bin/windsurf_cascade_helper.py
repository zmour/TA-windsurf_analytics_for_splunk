"""Modular input: Windsurf Team Analytics Add-on for Splunk - Cascade analytics. Pulls records from the vendor REST API with a checkpoint, retries and the add-on proxy."""
import hashlib
import json
import os
import re
import time
from datetime import datetime, timezone

import requests
from splunklib import modularinput as smi

import ta_common

CFG = json.loads(r"""{"method": "POST", "path": "/api/v1/CascadeAnalytics", "auth": "body", "body_key": "service_key", "body": {"group_name": "{group_name}", "start_timestamp": "{since}", "end_timestamp": "{until}", "query_requests": [{"cascade_lines": {}}, {"cascade_runs": {}}, {"cascade_tool_usage": {}}]}, "items": "queryResults", "time_fields": ["day", "date"], "paging": "none", "overlap": 86400, "base_url": "https://server.codeium.com"}""")
RETRY = (429, 500, 502, 503, 504)


def _ts(v):
    """Epoch seconds from ISO 8601 or epoch (s or ms); None if unreadable."""
    if v in (None, ""):
        return None
    if isinstance(v, (int, float)) or re.fullmatch(r"\d+(\.\d+)?", str(v)):
        f = float(v)
        return f / 1000 if f > 1e12 else f
    try:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def iso(t):
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def dig(obj, path):
    for k in path.split("."):
        obj = obj.get(k) if isinstance(obj, dict) else None
    return obj


def fill(obj, ctx):
    """Replace {placeholders}; a value that is only one placeholder keeps the context type; empty values are dropped."""
    if isinstance(obj, str):
        m = re.fullmatch(r"\{(\w+)\}", obj)
        if m:
            return ctx.get(m.group(1), "")
        return re.sub(r"\{(\w+)\}", lambda m: str(ctx.get(m.group(1), "")), obj)
    if isinstance(obj, dict):
        out = {k: fill(v, ctx) for k, v in obj.items()}
        return {k: v for k, v in out.items() if v not in ("", None)}
    if isinstance(obj, list):
        return [fill(v, ctx) for v in obj]
    return obj


def items_of(body, key):
    if isinstance(body, str):  # newline-delimited JSON
        return [json.loads(l) for l in body.splitlines() if l.strip().startswith("{")]
    if isinstance(body, list):
        return body
    if not isinstance(body, dict):
        return []
    for k in ([key] if key else []) + ["data", "events", "items", "results", "logs", "trails", "queryResults"]:
        if isinstance(dig(body, k), list):
            return dig(body, k)
    return next((v for v in body.values() if isinstance(v, list)), [])


def flatten(rows):
    """One record per day, run or tool instead of one nested block per query; numeric strings become numbers."""
    for block in rows:
        for metric, inner in (block.items() if isinstance(block, dict) else []):
            for r in (inner.get(metric) or []) if isinstance(inner, dict) else []:
                yield dict({k: int(v) if isinstance(v, str) and v.isdigit() else v for k, v in r.items()}, metric=metric)


def auth_parts(acc):
    a, key = CFG["auth"], acc.get("api_key", "")
    if a == "bearer":
        return {"headers": {"Authorization": "Bearer " + key}}
    if a == "basic":
        return {"auth": (acc.get("username") or CFG.get("basic_user", "api"), key)}
    if a.startswith("header:"):
        return {"headers": {a[7:]: key}}
    return {"body": {CFG.get("body_key", "api_key"): key}}  # key sent in the JSON body (vendor requirement)


def call(session, method, url, proxies, auth, params, body, sleep, retries, timeout, verify):
    if "body" in auth:
        body = dict(body or {}, **auth["body"])
    for attempt in range(retries + 1):
        r = session.request(method, url, params=params or None, json=body, headers=auth.get("headers", {}), auth=auth.get("auth"),
                            proxies=proxies, timeout=timeout, verify=verify)
        if r.status_code in RETRY and attempt < retries:
            ra = str((getattr(r, "headers", None) or {}).get("Retry-After", ""))
            sleep(min(float(ra) if ra.isdigit() else 2 ** attempt, 60))
            continue
        if r.status_code >= 400:
            raise RuntimeError("HTTP %d from %s" % (r.status_code, url.split("?")[0]))
        try:
            return r.json()
        except ValueError:
            return r.text


def collect(acc, inp, proxies, state, session=requests, sleep=time.sleep, now=None, retries=3, timeout=60):
    """Yield (epoch, record) newer than the checkpoint; update state['last'] and state['ids'] when exhausted."""
    now = now or time.time()
    first = now - 86400 * int(inp.get("start_days") or 1)
    since = max(float(state.get("last", first)) - CFG.get("overlap", 300), now - 86400 * 30)
    seen, ids, newest = set(state.get("ids", [])), [], float(state.get("last", 0))
    ctx = dict(inp, since=iso(since), until=iso(now), since_date=iso(since)[:10], until_date=iso(now)[:10],
               since_s=int(since), until_s=int(now), days=(datetime.fromtimestamp(now, timezone.utc).date() - datetime.fromtimestamp(since, timezone.utc).date()).days, limit=CFG.get("limit", 100))
    base = (acc.get("base_url") or CFG["base_url"]).strip().rstrip("/")
    verify = str(acc.get("verify_ssl", "1")).lower() in ("1", "true")
    auth, method = auth_parts(acc), CFG.get("method", "GET")
    page, offset, cursor = CFG.get("page_start", 1), 0, None
    drop = set(CFG.get("redact", [])) if str(inp.get("redact_content", "1")).lower() in ("1", "true") else set()
    for _ in range(CFG.get("max_pages", 200)):
        ctx.update(page=page, offset=offset)
        params, body = fill(CFG.get("params", {}), ctx), (fill(CFG.get("body", {}), ctx) if method == "POST" else None)
        if cursor:
            (params if method == "GET" else body)[CFG["cursor_param"]] = cursor
        resp = call(session, method, base + fill(CFG["path"], ctx), proxies, auth, params, body, sleep, retries, timeout, verify)
        rows, older = list(flatten(items_of(resp, CFG.get("items")))), False
        for r in rows:
            if not isinstance(r, dict):
                continue
            t = next((_ts(dig(r, f)) for f in CFG.get("time_fields", []) if _ts(dig(r, f))), None) or now
            if t < since:
                older = True
                continue
            rid = next((str(dig(r, f)) for f in CFG.get("id_fields", ["id"]) if dig(r, f)), "") \
                or hashlib.sha256(json.dumps(r, sort_keys=True).encode()).hexdigest()
            if rid in seen:
                continue
            seen.add(rid)
            ids.append(rid)
            newest = max(newest, t)
            yield t, {k: v for k, v in r.items() if k not in drop}
        paging, full = CFG.get("paging", "none"), len(rows) >= CFG.get("limit", 100)
        if CFG.get("desc") and older:
            break
        if paging == "page" and rows and (resp.get(CFG["more_key"]) if CFG.get("more_key") and isinstance(resp, dict) else full):
            page += 1
            continue
        if paging == "offset" and full:
            offset += len(rows)
            continue
        if paging == "cursor" and rows and isinstance(resp, dict) and dig(resp, CFG["cursor_path"]):
            cursor = dig(resp, CFG["cursor_path"])
            continue
        break
    state["last"] = newest or since + CFG.get("overlap", 300)
    state["ids"] = (list(state.get("ids", [])) + ids)[-5000:]


def validate_input(definition):
    return


def stream_events(inputs, ew):
    sk = inputs.metadata["session_key"]
    for name, item in inputs.inputs.items():
        logger = ta_common.logger_for(sk, "windsurf_cascade")
        ckpt = os.path.join(inputs.metadata["checkpoint_dir"], re.sub(r"[^\w.-]", "_", name) + ".json")
        try:
            state = json.load(open(ckpt)) if os.path.exists(ckpt) else {}
            acc = ta_common.get_account(sk, item["account"])
            settings = ta_common.get_settings(sk)
            extra = settings.get("additional_parameters") or {}
            n = 0
            for t, rec in collect(acc, item, ta_common.proxies_from(settings), state,
                                  retries=int(extra.get("max_retries") or 3), timeout=int(extra.get("timeout") or 60)):
                ew.write_event(smi.Event(data=json.dumps(rec, default=str), time="%.3f" % t, index=item.get("index", "default"),
                                         sourcetype="windsurf:cascade", source=name))
                n += 1
            with open(ckpt + ".tmp", "w") as f:
                json.dump(state, f)
            os.replace(ckpt + ".tmp", ckpt)  # checkpoint written only after every event was sent
            logger.info("input=%s account=%s events=%d", name, item["account"], n)
        except Exception as e:  # the API key is never logged
            logger.error("input=%s account=%s error=%s: %s", name, item.get("account"), type(e).__name__, str(e)[:300])
