

import argparse
import json
import os
import sqlite3
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

_APP_DB = os.getenv("APP_DB_PATH") or os.path.join(_ROOT, "data", "app.db")
sys.path.insert(0, _ROOT)

from core import media_gc as _mgc


def _conn(readonly=True):
    if readonly:
        return sqlite3.connect("file:%s?mode=ro" % _APP_DB.replace("\\", "/"),
                               uri=True, timeout=30)
    return sqlite3.connect(_APP_DB, timeout=30)


def _load_ids(conn, table, col="id"):
    try:
        return {r[0] for r in conn.execute("SELECT %s FROM %s" % (col, table))}
    except sqlite3.OperationalError:
        return set()


def _data(raw):
    try:
        return json.loads(raw or "{}")
    except Exception:
        return {}


def _urls_of(rec):
    
    return _mgc.urls_in(json.dumps(rec, ensure_ascii=False)) if rec else []


def scan(dry_run=True, include_null=False):
    
    if not os.path.isfile(_APP_DB):
        return {"error": "app.db 不存在", "dead": {}, "suspect": {}, "files": {}, "counts": {}}

    c = _conn(readonly=True)
    try:
        live_sessions = _load_ids(c, "sessions")
        live_agents = _load_ids(c, "agent_sessions")
        tombstones = _load_ids(c, "deleted_sessions")
        dead_sessions = tombstones | ((live_sessions | live_agents) - live_sessions - live_agents)

        known_sessions = live_sessions | live_agents
        task_ids = _load_ids(c, "tasks", "tid")

        dead = {"tasks": [], "history": [], "agent_runs": [],
                "image_jobs": [], "asset_content": []}
        suspect = {k: [] for k in dead}


        try:
            for tid, raw in c.execute("SELECT tid, data FROM tasks"):
                sid = _data(raw).get("session_id")
                if sid and sid in tombstones:
                    dead["tasks"].append(tid)
                elif sid and sid not in known_sessions:
                    dead["tasks"].append(tid)
                elif not sid:
                    suspect["tasks"].append(tid)
        except sqlite3.OperationalError:
            pass


        try:
            for hid, raw in c.execute("SELECT id, data FROM history"):
                sid = _data(raw).get("sessionId")
                if sid and sid in tombstones:
                    dead["history"].append(hid)
                elif sid and sid not in known_sessions:
                    dead["history"].append(hid)
                elif not sid:
                    suspect["history"].append(hid)
        except sqlite3.OperationalError:
            pass


        try:
            for rid, sid in c.execute("SELECT id, session_id FROM agent_runs"):
                if sid and (sid in tombstones or sid not in live_agents):
                    dead["agent_runs"].append(rid)
                elif not sid:
                    suspect["agent_runs"].append(rid)
        except sqlite3.OperationalError:
            pass


        try:
            for jid, tid in c.execute("SELECT id, task_id FROM image_jobs"):
                if not tid or str(tid).lower() in ("none", "null", ""):
                    dead["image_jobs"].append(jid)
                elif str(tid) not in task_ids:
                    dead["image_jobs"].append(jid)
        except sqlite3.OperationalError:
            pass


        try:
            for name in c.execute("SELECT name FROM asset_content"):
                n = name[0]
                if not os.path.isfile(os.path.join(_ROOT, "storage", "assets", n)):
                    dead["asset_content"].append(n)
        except sqlite3.OperationalError:
            pass
    finally:
        c.close()



    if suspect["tasks"] or suspect["history"]:
        candidate = {(k, str(rid)) for k, ids in suspect.items() for rid in ids}
        candidate |= {(k, str(rid)) for k, ids in dead.items() for rid in ids
                      if k in ("tasks", "history")}
        safe = _suspect_only_refs(suspect, candidate)
        kept = {k: [rid for rid in ids if (k, str(rid)) in safe]
                for k, ids in suspect.items()}
        suspect = kept

    files = _mgc.sweep(dry_run=True)
    orphan_dirs = _orphan_job_dirs()
    counts = {
        "dead": {k: len(v) for k, v in dead.items()},
        "suspect": {k: len(v) for k, v in suspect.items()},
        "files": {"count": files.get("count", 0), "bytes": files.get("bytes", 0)},
        "orphan_dirs": len(orphan_dirs),
    }
    return {"dead": dead, "suspect": suspect,
            "files": files.get("orphans", {}), "orphan_job_dirs": orphan_dirs,
            "counts": counts, "include_null": include_null}


def _orphan_job_dirs():
    
    root = os.path.join(_ROOT, "storage", "longvideo_jobs")
    if not os.path.isdir(root):
        return []
    c = _conn(readonly=True)
    try:
        live = {r[0] for r in c.execute("SELECT id FROM lv_jobs")}
    except sqlite3.OperationalError:
        return []
    finally:
        c.close()
    out = []
    root_real = os.path.realpath(root)
    for name in sorted(os.listdir(root)):
        d = os.path.join(root, name)
        if not os.path.isdir(d) or name in live:
            continue
        if os.path.basename(d) != name:
            continue
        if os.path.dirname(os.path.realpath(d)) != root_real:
            continue
        out.append(name)
    return out


def _suspect_only_refs(suspect, candidate):
    
    out = {}
    c = _conn(readonly=True)
    try:
        for table, idcol in (("tasks", "tid"), ("history", "id")):
            ids = suspect.get(table, [])
            if not ids:
                continue
            q = ",".join("?" * len(ids))
            for rid, raw in c.execute("SELECT %s, data FROM %s WHERE %s IN (%s)"
                                      % (idcol, table, idcol, q), ids):
                urls = _urls_of(_data(raw))
                pairs = _mgc.urls_to_pairs(urls)
                if not pairs:

                    out[(table, str(rid))] = True
                    continue
                only_within = True
                for kind, key in pairs:
                    refs = _mgc.find_references(kind, key, limit=64)
                    for ref in refs:
                        who = (ref.get("table"), str(ref.get("id")))
                        if who not in candidate:
                            only_within = False
                            break
                    if not only_within:
                        break
                out[(table, str(rid))] = only_within
    finally:
        c.close()
    return out


def _delete_dead(dead, verbose=True):
    
    removed = {}
    c = _conn(readonly=False)
    try:
        for table, idcol in (("tasks", "tid"), ("history", "id"),
                             ("agent_runs", "id"), ("image_jobs", "id")):
            ids = dead.get(table, [])
            if not ids:
                continue
            q = ",".join("?" * len(ids))
            cur = c.execute("DELETE FROM %s WHERE %s IN (%s)" % (table, idcol, q), ids)
            removed[table] = cur.rowcount
        names = dead.get("asset_content", [])
        for i in range(0, len(names), 200):
            chunk = names[i:i + 200]
            q = ",".join("?" * len(chunk))
            c.execute("DELETE FROM asset_content WHERE name IN (%s)" % q, chunk)
        removed["asset_content"] = len(names)
        c.commit()
    except Exception:
        c.rollback()
        raise
    finally:
        c.close()
    if verbose:
        print("  删记录:", ", ".join("%s=%d" % (k, v) for k, v in removed.items()))
    return removed


def sweep_all(dry_run=True, include_null=False, verbose=True):
    
    rep = scan(dry_run=True, include_null=include_null)
    if rep.get("error"):
        return rep
    dead = {k: list(v) for k, v in rep["dead"].items()}
    suspect = {k: list(v) for k, v in rep["suspect"].items() if include_null}
    if include_null:
        for k, v in suspect.items():
            dead[k] = dead.get(k, []) + v

    result = {"dry_run": dry_run, "removed_records": {}, "files": {}, "orphan_dirs": []}
    if dry_run:
        result["would_remove"] = {k: len(v) for k, v in dead.items()}
        result["orphan_dirs"] = rep.get("orphan_job_dirs", [])
    else:
        result["removed_records"] = _delete_dead(dead, verbose=verbose)

        result["files"] = _mgc.sweep(dry_run=False)



        try:
            from core import thumbs as _thumbs
            result["thumbs_removed"] = len(_thumbs.sweep_orphans())
        except Exception as e:
            print("  [warn] 清孤儿缩略图失败: %s" % e)
            result["thumbs_removed"] = 0


        try:
            from longvideo_api import _core as _lv
            dr = _lv.sweep_orphan_job_dirs(db_path=_APP_DB, dry_run=False, verbose=verbose)
            result["orphan_dirs"] = dr.get("dirs", [])
        except Exception as e:
            print("  [warn] 清孤儿任务目录失败: %s" % e)
    result["report"] = rep
    return result


def _fmt(rep):
    out = []
    out.append("== 孤儿记录 ==")
    for k, v in rep["counts"]["dead"].items():
        if v:
            out.append("  确定  %-15s %4d" % (k, v))
    for k, v in rep["counts"]["suspect"].items():
        if v:
            out.append("  疑似  %-15s %4d  (归属为空，加 --include-null 才纳入)" % (k, v))
    f = rep["counts"]["files"]
    out.append("== 孤儿文件 ==")
    out.append("  %d 个 / %.1f MB（全库零引用，由 media_gc 判定）"
               % (f["count"], f["bytes"] / 1048576.0))
    od = rep["counts"].get("orphan_dirs", 0)
    if od:
        out.append("== 孤儿任务目录 ==")
        out.append("  %d 个（lv_jobs 已无此记录，中间产物目录）" % od)
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser(description="孤儿记录治理（默认只报告）")
    ap.add_argument("--apply", action="store_true", help="真删（先删记录，再回收文件）")
    ap.add_argument("--include-null", action="store_true",
                    help="连归属为空的疑似孤儿一起清（须确认是唯一引用者）")
    args = ap.parse_args()

    if not args.apply:
        rep = scan(include_null=args.include_null)
        print(_fmt(rep))
        print("\n[dry-run] 未改动任何数据。加 --apply 才会执行。")
        return


    import shutil
    import time
    bak = "%s.bak_%s" % (_APP_DB, time.strftime("%Y%m%d_%H%M%S"))
    shutil.copy2(_APP_DB, bak)
    print("已备份:", bak)

    res = sweep_all(dry_run=False, include_null=args.include_null)
    print(_fmt(res["report"]))
    fr = res["files"]
    print("\n[apply] 文件回收: %d 个 / %.1f MB"
          % (fr.get("count", 0), fr.get("bytes", 0) / 1048576.0))
    print("[apply] 孤儿任务目录清理: %d 个" % len(res.get("orphan_dirs", [])))
    print("[apply] 完成。")


if __name__ == "__main__":
    main()
