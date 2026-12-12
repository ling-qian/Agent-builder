# -*- coding: utf-8 -*-
__doc__ = "执行看板 v1.0\n\n定位：`orchestrator.py status` 是**按卡**看的——它告诉你哪张卡在哪一格，\n但管理要问的是**按人**的：谁在干、谁被卡、卡在谁身上、谁空着。\n\n本脚本只做这一件事：把 10 张卡的状态重新聚合成 14 个人的处境。\n\n五态判据（都来自证据，不靠猜）：\n\n    在干   有 dispatched/failed 的卡，且派发未超 stall_days\n    停滞   有 dispatched/failed 的卡，派发已超 stall_days 且产出零变化\n    被卡   只有 blocked 的卡，自己没有在手的活\n    已交付 全部卡都是 accepted/closed\n    空闲   一张卡都没有\n\n「卡点」不是复述 blocked 的原因，而是**归因到人 + 数清还剩几条**：\n    signer 待填      → 人（AIP）\n    依赖未验收        → 上游卡的 owner\n    blocked_by 非空  → unblock_owner\n    未到执行日        → 时间\n\n为什么要数「还剩几条」：OPS 那张卡不是「填个名字就开工」，\n填完名字还有「30 天返工记录导出权限未确认」。只报第一条，\n管理者会以为打完一个电话就通了。\n\n口径（沿用既有决定，不另立一套）：\n  - 归属只认任务卡 owner，不按目录猜（DEC-20261210-001）\n  - 交付 = 卡上 outputs 里已落盘的件数，不看「说做完了」\n  - 本脚本**只读**，不推进状态；推进归 orchestrator.py cycle\n\n用法：\n    python3 assets/board.py                      # 终端看板\n    python3 assets/board.py --html               # 同时出 docs/orchestration/board.html\n    python3 assets/board.py --as-of 2026-12-14   # 演练某天\n    python3 assets/board.py --json               # 机器可读\n退出码：0 正常 / 1 自检发现不一致（幽灵卡、未纳入编排、owner 不存在）\n"

import sys
import re
import json
import time
import datetime
import pathlib
import unicodedata
import html as H
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import check_taskcard as C
import orchestrator as O

CONF_PATH = HERE / "orchestration.json"


# --------------------------------------------------------------------------
# 参数
# --------------------------------------------------------------------------
def arg(name, default=None):
    for i, a in enumerate(sys.argv):
        if a == name and i + 1 < len(sys.argv):
            return sys.argv[i + 1]
    return default


def flag(name):
    return name in sys.argv


def today():
    v = arg("--as-of")
    if v:
        return datetime.date.fromisoformat(v)
    return datetime.date.today()


def load_conf():
    return json.loads(CONF_PATH.read_text(encoding="utf-8"))


def load_state():
    p = O.state_path()
    if not p.exists():
        return {"cards": {}}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except ValueError:
        return {"cards": {}}


# --------------------------------------------------------------------------
# 人：从角色卡读，不自己维护一份名单
# --------------------------------------------------------------------------
def roles():
    out = {}
    for f in sorted((O.root() / "agents").glob("*.md")):
        txt = f.read_text(encoding="utf-8")
        fm = C.parse_frontmatter(txt) or {}
        m = re.search(r"^#\s+(.+)$", txt, re.M)
        tier = re.search(r"层级[：:]\s*(\S+)", txt)
        out[f.stem.upper()] = {
            "title": (m.group(1).strip() if m else f.stem),
            "desc": str(fm.get("description", "")).split("；")[0],
            "tier": (tier.group(1) if tier else "—"),
        }
    return out


def _post_name(signer, owner):
    """From placeholder text recover which name is missing: 运营负责人（姓名待填）→ 运营负责人"""
    m = re.search(r"待填[：:]\s*([^（）()]+?)(?:姓名)?[）)]?$", signer)
    if m:
        return m.group(1).strip()
    return re.sub(r"[（(].*?[）)]", "", signer).strip() or f"{owner} 对应的业务负责人"


def blockers(fm, cid, accepted, td, owners):
    """该卡**全部**卡点，按「解了才可能开工」排序。返回 list[dict]。

    只报 blocked/planned/rejected 的卡；已派发的卡卡点已解，不再报。
    """
    out = []
    signer = str(fm.get("signer") or "").strip()
    if not signer or C.PLACEHOLDER.search(signer) or signer.lower() in C.AGENTS:
        out.append({
            "card": cid, "kind": "signer", "who": "人（AIP）",
            "what": f"定「{_post_name(signer, fm.get('owner'))}」签字人",
            "due": str(fm.get("unblock_due") or "—"), "by_machine": False,
        })
    deps = [str(d) for d in (fm.get("depends_on") or [])]
    miss = [d for d in deps if d not in accepted]
    if miss:
        who = "、".join(dict.fromkeys(owners.get(d, "未知") for d in miss))
        out.append({
            "card": cid, "kind": "dep", "who": who,
            "what": f'{"、".join(miss)} 未验收', "due": "—", "by_machine": False,
        })
    bb = str(fm.get("blocked_by") or "").strip()
    if bb not in ("", "无", "无。"):
        out.append({
            "card": cid, "kind": "blocked_by",
            "who": str(fm.get("unblock_owner") or "—"),
            "what": bb,
            "due": str(fm.get("unblock_due") or "—"),
            "by_machine": False,
        })
    return out


# --------------------------------------------------------------------------
# 产出与心跳
# --------------------------------------------------------------------------
def output_files(fm, changed):
    """产出文件清单，带**真实 mtime**。

    心跳只能来自产出文件的 mtime，不能用「页面刷新时间」或「上次 cycle 的时间」——
    那两样在没人干活时也一直在变，等于给停摆的人发一张「在干」的假证。
    """
    out = []
    for o in (fm.get("outputs") or []):
        if not isinstance(o, dict):
            continue
        rel = str(o.get("path") or "")
        if not rel:
            continue
        p = O.root() / rel
        try:
            stt = p.stat()
            out.append({
                "path": rel, "exists": True, "size": stt.st_size,
                "mtime": round(stt.st_mtime, 3),
                "mtime_iso": datetime.datetime.fromtimestamp(stt.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
                "changed": rel in changed,
            })
        except OSError:
            out.append({
                "path": rel, "exists": False, "size": 0, "mtime": None,
                "mtime_iso": None, "changed": False,
            })
    return out


def heartbeat(last_touch, now=None):
    """live ≤10 分钟 / warm ≤24 小时 / cold 更久 / none 无产出文件。

    阈值跟 GitHub 的「刚推送 / 今天 / 更早」对齐，不自己发明一套。
    """
    if not last_touch:
        return "none"
    now = now or datetime.datetime.now().timestamp()
    age = now - last_touch
    if age <= 600:
        return "live"
    if age <= 86400:
        return "warm"
    return "cold"


HB_LABEL = {"live": "刚有产出", "warm": "24 小时内", "cold": "超过 24 小时", "none": "尚无产出"}


def hb_text(last_touch, hb):
    """心跳的静态文案。前端每秒会用同一套措辞重算一遍，两边必须一致。"""
    if not last_touch:
        return "○ " + HB_LABEL["none"]
    d = max(0, datetime.datetime.now().timestamp() - last_touch)
    if d < 60:
        t = f"{int(d)} 秒前"
    elif d < 3600:
        t = f"{int(d // 60)} 分钟前"
    elif d < 86400:
        t = f"{int(d // 3600)} 小时前"
    else:
        t = f"{int(d // 86400)} 天前"
    return "● " + t + "有产出"


# --------------------------------------------------------------------------
# 采集
# --------------------------------------------------------------------------
def collect(td):
    conf = load_conf()
    board_conf = conf.get("board", {})
    stall_days = int(board_conf.get("stall_days", 2))
    st = load_state()
    rl = roles()

    cards, owners = [], {}
    for p in sorted(O.card_dir().glob("*.md")):
        fm = C.parse_frontmatter(p.read_text(encoding="utf-8")) or {}
        cid = str(fm.get("id") or p.stem)
        owners[cid] = str(fm.get("owner") or "").upper()

    accepted = set()
    for cid, s in (st.get("cards") or {}).items():
        if (s or {}).get("state") in ("accepted", "closed"):
            accepted.add(cid)

    for p in sorted(O.card_dir().glob("*.md")):
        fm = C.parse_frontmatter(p.read_text(encoding="utf-8")) or {}
        cid = str(fm.get("id") or p.stem)
        e = (st.get("cards") or {}).get(cid, {})
        state = e.get("state", "planned")

        outs = [o for o in (fm.get("outputs") or []) if isinstance(o, dict)]

        disp_on = None
        for h in reversed(e.get("history") or []):
            if h.get("state") == "dispatched":
                disp_on = h.get("date")
                break
        stall = (td - datetime.date.fromisoformat(disp_on)).days if disp_on else None

        # 已验收的卡也要算 changed：签收之后被私下改过，看板必须看得见，
        # 否则「交付后改动」永远发现不了。
        seen_states = ("dispatched", "failed", "verified", "accepted", "closed")
        changed = O.changed_outputs(e, fm) if state in seen_states else []

        files = output_files(fm, changed)

        if state in ("dispatched", "failed"):
            landed = len(changed)
        elif state in ("verified", "accepted", "closed"):
            # DEC：已交 = (签收过 ∪ 派发后变过) ∩ 文件仍存在。
            # 只认 changed 会让「验收时指纹被更新为签收版本」的卡永久显示 0。
            deliv = e.get("delivered") or {}
            landed = sum(1 for f in files if f["exists"] and (f["path"] in deliv or f["changed"]))
        else:
            landed = None

        try:
            exe = datetime.date.fromisoformat(str(fm.get("date")))
        except ValueError:
            exe = None
        wait_until = str(exe) if exe and exe > td else None

        deps_miss = [str(d) for d in (fm.get("depends_on") or []) if str(d) not in accepted]

        cards.append({
            "id": cid,
            "owner": owners[cid],
            "phase": str(fm.get("phase") or ""),
            "date": str(fm.get("date") or ""),
            "goal": str(fm.get("goal") or ""),
            "state": state,
            "why": e.get("why", ""),
            "outputs": len(outs),
            "landed": landed,
            "changed": changed,
            "files": files,
            "last_touch": max((f["mtime"] for f in files if f["mtime"] and f["changed"]), default=None),
            "deps_unaccepted": deps_miss,
            "history": e.get("history") or [],
            "dispatched_on": disp_on,
            "stall_days": stall,
            "wait_until": wait_until,
            "is_gate": O.is_gate(fm),
            "blockers": (blockers(fm, cid, accepted, td, owners)
                         if state in ("blocked", "planned", "rejected_card") else []),
        })

    # 谁在等谁：只记「上游不是自己人」的边，否则自证循环会画出假箭头
    wait_on, blocks = {}, {}
    for c in cards:
        for d in c["deps_unaccepted"]:
            up = owners.get(d, "")
            if up and up != c["owner"]:
                wait_on.setdefault(c["owner"], set()).add(up)
                blocks.setdefault(up, set()).add(c["owner"])

    people = []
    for code, meta in rl.items():
        mine = [c for c in cards if c["owner"] == code]
        states = [c["state"] for c in mine]
        active = [c for c in mine if c["state"] in ("dispatched", "failed")]
        held = [c for c in mine if c["state"] in ("blocked", "rejected_card", "planned")]

        if active:
            worst = max((c["stall_days"] or 0) for c in active)
            status = "stalled" if worst >= stall_days else "working"
        elif held:
            status = "blocked"
        elif mine and all(s in ("accepted", "closed") for s in states):
            status = "done"
        else:
            status = "idle"

        if active:
            focus = max(active, key=lambda c: c["stall_days"] or 0)
        elif held:
            focus = min(held, key=lambda c: (c["date"] or 9999, c["id"]))
        elif mine:
            focus = mine[0]
        else:
            focus = None

        allb = [b for c in mine for b in c["blockers"]]
        touch = max((c["last_touch"] for c in mine if c["last_touch"]), default=None)

        people.append({
            "code": code,
            "title": meta["title"],
            "desc": meta["desc"],
            "tier": meta["tier"],
            "status": status,
            "cards": [c["id"] for c in mine],
            "n_cards": len(mine),
            "n_active": len(active),
            "n_held": len(held),
            "focus": focus,
            "blockers": allb,
            "need_human": [b for b in allb if b["who"].startswith("人")],
            "outputs": sum(c["outputs"] for c in mine if c["landed"] is not None),
            "landed": sum(c["landed"] for c in mine if c["landed"] is not None),
            "last_touch": touch,
            "heartbeat": heartbeat(touch),
            "waiting_on": sorted(wait_on.get(code, ())),
            "blocking": sorted(blocks.get(code, ())),
            "next": next_action(status, mine, allb, td),
        })

    # ---- 自检告警：看板说假话的三种来源 ----
    warns = []
    card_ids = {c["id"] for c in cards}
    state_ids = set(st.get("cards") or {})
    if card_ids - state_ids:
        warns.append(f"有 {len(card_ids - state_ids)} 张卡在 taskcards/ 里但没进编排状态："
                     f'{"、".join(sorted(card_ids - state_ids))}——跑一次 cycle')
    if state_ids - card_ids:
        warns.append(f"状态里有 {len(state_ids - card_ids)} 张幽灵卡（taskcards/ 已不存在）："
                     f'{"、".join(sorted(state_ids - card_ids))}')
    ghost_owner = sorted({c["owner"] for c in cards if c["owner"] not in rl})
    if ghost_owner:
        warns.append(f'卡派给了不存在的角色：{"、".join(ghost_owner)}')

    # ---- 排期风险：数据没错，但会误期 ----
    risks = []
    for c in cards:
        if c["state"] in ("accepted", "closed"):
            continue
        try:
            d = datetime.date.fromisoformat(c["date"])
        except ValueError:
            continue
        if d < td:
            risks.append(f'{c["id"]} 执行日 {c["date"]} 已过，当前 {c["state"]}'
                         f'——逾期 {(td - d).days} 天')

    # ---- 待人动作：同卡同人合并，避免待办虚高 ----
    merged = {}
    for p in people:
        for b in p["need_human"]:
            k = (b["card"], b["who"], b["due"])
            merged.setdefault(k, {"card": b["card"], "who": b["who"], "due": b["due"],
                                  "agents": [], "items": []})
            if p["code"] not in merged[k]["agents"]:
                merged[k]["agents"].append(p["code"])
            merged[k]["items"].append(b["what"])
    need = sorted(merged.values(), key=lambda x: (x["due"] or 9999, x["card"]))

    # ---- 死线落在周末：下一个工作日是缓冲的终点，不是「还剩一天」 ----
    by_due = {}
    for n in need:
        try:
            d = datetime.date.fromisoformat(n["due"])
        except ValueError:
            continue
        if d.weekday() >= 5:
            nxt = d
            while nxt.weekday() >= 5:
                nxt = nxt + datetime.timedelta(days=1)
            by_due.setdefault(n["due"], [str(nxt), d.weekday(), []])[2].append(n["card"])
    for due, (nxt, wd, cids) in sorted(by_due.items()):
        risks.append(f"{due}（周{'六日'[wd - 5]}）是 {'、'.join(cids)} 的死线，当天没人上班"
                     f"——实际只剩 {nxt} 一天缓冲")

    # ---- 未来 N 天负荷 ----
    horizon_days = int(board_conf.get("horizon_days", 7))
    horizon = []
    for i in range(horizon_days):
        d = td + datetime.timedelta(days=i)
        cs = [c for c in cards if c["date"] == str(d)]
        human = [n for n in need if n["due"] == str(d)]
        horizon.append({
            "date": str(d),
            "dow": "一二三四五六日"[d.weekday()],
            "cards": [c["id"] for c in cs],
            "people": sorted({c["owner"] for c in cs}),
            "human_deadlines": [{"agents": n["agents"], "card": n["card"],
                                 "items": len(n["items"])} for n in human],
            "is_today": d == td,
        })

    # ---- 事件流：新的在前，只到日 ----
    events, seq = [], 0
    for c in cards:
        for h in (c["history"] or []):
            seq += 1
            events.append({
                "date": str(h.get("date") or ""),
                "state": str(h.get("state") or ""),
                "why": str(h.get("why") or ""),
                "card": c["id"],
                "owner": c["owner"],
                "_seq": seq,
            })
    events.sort(key=lambda x: (x["date"], x["_seq"]), reverse=True)
    events = [{k: v for k, v in x.items() if k != "_seq"} for x in events[:40]]

    return {
        "date": str(td),
        "generated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
        "stall_days": stall_days,
        "people": people,
        "cards": cards,
        "warns": warns,
        "risks": risks,
        "need": need,
        "horizon": horizon,
        "events": events,
        "kpi": {
            "working": sum(1 for p in people if p["status"] == "working"),
            "stalled": sum(1 for p in people if p["status"] == "stalled"),
            "held_cards": sum(1 for c in cards if c["state"] in ("blocked", "planned", "rejected_card")),
            "held_people": sum(1 for p in people if p["status"] == "blocked"),
            "idle": sum(1 for p in people if p["status"] == "idle"),
            "done": sum(1 for p in people if p["status"] == "done"),
            "need_human": len(need),
            "landed": sum(c["landed"] for c in cards if c["landed"] is not None),
            "outputs": sum(c["outputs"] for c in cards if c["landed"] is not None),
        },
    }


# --------------------------------------------------------------------------
# 一句话下一步
# --------------------------------------------------------------------------
def next_action(status, mine, allb, td):
    """给管理者一句能直接照做的话，不写「跟进」「关注」这类空话。"""
    if status == "idle":
        return "—"
    if status == "done":
        return "全部交付完毕，无待办"
    if status in ("working", "stalled"):
        act = [c for c in mine if c["state"] in ("dispatched", "failed")]
        c = max(act, key=lambda c: c["stall_days"] or 0)
        held = [x for x in mine if x["state"] in ("blocked", "planned", "rejected_card")]
        tail = f"；另有 {len(held)} 卡" if held else ""
        if status == "stalled":
            return f"已派 {c['stall_days']} 天零产出 → 转 L-B/L-C{tail}"
        return f"已派发，cycle 自动验收{tail}"

    parts = []
    human = [b for b in allb if b["who"].startswith("人")]
    if human:
        due = min((b["due"] for b in human), default="—")
        parts.append(f"{len(human)} 项待人（{md(due)}）")
    if any(b["kind"] == "dep" for b in allb):
        parts.append("等上游")

    exe = mine[0]["date"] if mine else "—"
    wait = mine[0].get("wait_until") if mine else None
    if not parts:
        if not wait:
            return "等下一轮 cycle"
        return f"未到执行日 {md(wait)}，到期自动派发"
    return f'{"；".join(parts)} → 可派发（{md(exe)}）'


# --------------------------------------------------------------------------
# 终端文本
# --------------------------------------------------------------------------
def w(s):
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in str(s))


def pad(s, n):
    s = str(s)
    return s + " " * max(0, n - w(s))


def cut(s, n):
    s = str(s)
    if w(s) <= n:
        return s
    out = ""
    for ch in s:
        if w(out + ch) > n - 1:
            return out + "…"
        out += ch
    return out


def md(s):
    s = str(s)
    if len(s) >= 10:
        return s[5:]
    return s


ICON = {"working": "●", "stalled": "◐", "blocked": "■", "idle": "○", "done": "✓"}
LABEL = {"working": "在干", "stalled": "停滞", "blocked": "被卡", "idle": "空闲", "done": "已交付"}


def render_text(b):
    L = []
    k = b["kpi"]
    L.append("============================================================================================================")
    L.append(f'执行看板 · {b["date"]}　生成 {b["generated_at"]}　{len(b["people"])} 人 / '
             f'{len(b["cards"])} 张卡　停滞阈值 {b["stall_days"]} 天')
    L.append("============================================================================================================")
    L.append(f'在干 {k["working"]} 人　停滞 {k["stalled"]} 人　被卡 {k["held_cards"]} 张卡（'
             f'{k["held_people"]} 人无其他活）　空闲 {k["idle"]} 人　｜　已交 '
             f'{k["landed"]}/{k["outputs"]} 件　待人动作 {k["need_human"]} 项')
    L.append("---------------------------------------------------------------------------------------------------------------")
    L.append(pad("员工", 8) + pad("状态", 8) + pad("卡", 4) + pad("已交", 5)
             + pad("卡点（含被卡卡）", 40) + "下一步")
    L.append("---------------------------------------------------------------------------------------------------------------")
    order = {"blocked": 0, "stalled": 1, "working": 2, "done": 3, "idle": 4}
    for p in sorted(b["people"], key=lambda p: (order[p["status"]], -p["n_cards"], p["code"])):
        b0 = p["blockers"][0] if p["blockers"] else None
        btxt = f'{b0["who"]}：{b0["what"]}' if b0 else "—"
        rest = len(p["blockers"]) - 1
        if rest > 0:
            btxt += f"（+{rest}）"
        if b0 and p["status"] in ("working", "stalled"):
            btxt = f'被卡 {p["n_held"]} 卡 · {btxt}'
        outs = f'{p["landed"]}/{p["outputs"]}' if p["outputs"] else "—"
        L.append(pad(p["code"], 8) + pad(ICON[p["status"]] + LABEL[p["status"]], 8)
                 + pad(p["n_cards"], 4) + pad(outs, 5)
                 + pad(cut(btxt, 38), 40) + cut(p["next"], 45))
    L.append("---------------------------------------------------------------------------------------------------------------")
    if b.get("horizon"):
        L.append("未来 {} 天负荷：".format(len(b["horizon"])))
        for h in b["horizon"]:
            n = len(h["cards"])
            bar = "■" * n if n else "·"
            tag = " ← 今天" if h["is_today"] else ""
            who = "、".join(h["people"]) if h["people"] else ""
            if h["human_deadlines"]:
                tot = sum(x["items"] for x in h["human_deadlines"])
                ags = sorted({a for x in h["human_deadlines"] for a in x["agents"]})
                dl = f'待人 {tot} 项（{"、".join(ags)}）'
            else:
                dl = ""
            L.append(f'  {md(h["date"])} 周{h["dow"]}  {pad(bar, 6)}{pad(f"{n} 张", 6)}'
                     f'{pad(who, 24)}{dl}{tag}')
        L.append("---------------------------------------------------------------------------------------------------------------")
    if b["need"]:
        L.append(f'需要人动作 {len(b["need"])}{" 项（同卡同人已合并，按死线排序）："}')
        for n in b["need"]:
            who = "、".join(n["agents"])
            L.append(f'  · {n["due"]}　{who:8s} {n["card"]}')
            for it in n["items"]:
                L.append(f'{"      - "}{it}')
        L.append("------------------------------------------------------------------------------------------------------------")
    if b["warns"]:
        L.append("自检告警（看板可能说假话，先修这个）：")
        for x in b["warns"]:
            L.append(f"  ! {x}")
        L.append("---------------------------------------------------------------------------------------------------------------")
    if b.get("risks"):
        L.append("排期风险（数据没错，但会误期）：")
        for x in b["risks"]:
            L.append(f"  ! {x}")
        L.append("---------------------------------------------------------------------------------------------------------------")
    idle = [p["code"] for p in b["people"] if p["status"] == "idle"]
    if idle:
        L.append(f'空闲 {len(idle)} 人：{"、".join(idle)}{"　（计划里没有他们的活，不是失职，是还没排到）"}')
    return "\n".join(L)


CSS = "\n:root{--bg:#f6f8fa;--card:#fff;--line:#e3e8ef;--ink:#111827;--dim:#6b7280;\n--work:#2563eb;--stall:#d97706;--block:#dc2626;--idle:#9ca3af;--done:#059669}\n*{box-sizing:border-box}\nbody{margin:0;background:var(--bg);color:var(--ink);\nfont:14px/1.6 -apple-system,BlinkMacSystemFont,\"PingFang SC\",\"Helvetica Neue\",Arial,sans-serif}\n.wrap{max-width:1240px;margin:0 auto;padding:32px 24px 64px}\nheader{display:flex;align-items:baseline;gap:16px;margin-bottom:4px}\nh1{font-size:22px;margin:0;letter-spacing:.5px}\n.meta{color:var(--dim);font-size:12.5px}\n.kpis{display:grid;grid-template-columns:repeat(5,1fr);gap:12px;margin:22px 0 8px}\n.kpi{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px 16px}\n.kpi .n{font-size:26px;font-weight:600;line-height:1.1}\n.kpi .l{font-size:12.5px;color:var(--dim);margin-top:3px}\n.kpi.work .n{color:var(--work)}.kpi.stall .n{color:var(--stall)}\n.kpi.block .n{color:var(--block)}.kpi.idle .n{color:var(--idle)}\n.kpi.done .n{color:var(--done)}\nh2{font-size:14px;font-weight:600;margin:30px 0 10px;color:var(--dim);letter-spacing:1px}\ntable{width:100%;border-collapse:collapse;background:var(--card);\nborder:1px solid var(--line);border-radius:10px;overflow:hidden}\nth{text-align:left;font-weight:600;font-size:12.5px;color:var(--dim);\npadding:10px 12px;border-bottom:1px solid var(--line);background:#fafbfc;white-space:nowrap}\ntd{padding:11px 12px;border-bottom:1px solid #f0f3f7;vertical-align:top}\ntr:last-child td{border-bottom:none}\n.who{font-weight:600;white-space:nowrap}\n.who small{display:block;font-weight:400;color:var(--dim);font-size:11.5px;margin-top:1px}\n.badge{display:inline-flex;align-items:center;gap:5px;font-size:12.5px;\npadding:2px 9px;border-radius:20px;white-space:nowrap;font-weight:500}\n.badge i{width:7px;height:7px;border-radius:50%;display:inline-block}\n.b-working{background:#eff6ff;color:var(--work)}.b-working i{background:var(--work)}\n.b-stalled{background:#fffbeb;color:var(--stall)}.b-stalled i{background:var(--stall)}\n.b-blocked{background:#fef2f2;color:var(--block)}.b-blocked i{background:var(--block)}\n.b-idle{background:#f3f4f6;color:#6b7280}.b-idle i{background:var(--idle)}\n.b-done{background:#ecfdf5;color:var(--done)}.b-done i{background:var(--done)}\n.chip{display:inline-block;font-size:10.5px;padding:1px 6px;border-radius:5px;\nbackground:#f3f4f6;color:#4b5563;margin:0 3px 3px 0;\nfont-family:ui-monospace,SFMono-Regular,Menlo,monospace;letter-spacing:-.2px}\n.blank{color:#c3cad4}\n.num{font-variant-numeric:tabular-nums;font-weight:600}\n.num.zero{color:var(--block)}\n.num.full{color:var(--done)}\n.pct{font-size:11.5px;color:var(--dim)}\n.todo{background:#fffbeb;border:1px solid #fde68a;border-radius:10px;padding:4px 16px 14px}\n.todo ul{margin:6px 0 0;padding-left:18px}\n.todo li{margin:8px 0}\n.todo b{color:#b45309}\n.sub{color:var(--dim);font-size:12.5px;display:inline-block;margin-left:2px}\n.warn{background:#fef2f2;border:1px solid #fecaca;border-radius:10px;padding:12px 16px;\ncolor:#991b1b;font-size:13px;margin-top:16px}\n.warn div{margin:3px 0}\n.risk{background:#fff7ed;border:1px solid #fed7aa;border-radius:10px;padding:12px 16px;\ncolor:#9a3412;font-size:13px;margin-top:12px}\n.risk div{margin:3px 0}\n.hz{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:10px 16px}\n.hz .row{display:grid;grid-template-columns:104px 1fr 210px;gap:14px;align-items:center;\npadding:7px 0;font-size:13px;border-bottom:1px solid #f5f7fa}\n.hz .row:last-child{border-bottom:none}\n.hz .d{color:var(--dim);font-variant-numeric:tabular-nums;white-space:nowrap}\n.hz .row.today .d{color:var(--ink);font-weight:600}\n.hz .track{display:flex;gap:3px;align-items:center;min-height:18px}\n.hz .seg{height:15px;width:20px;flex:0 0 20px;background:#93c5fd;border-radius:3px}\n.hz .who{font-weight:400;color:var(--dim);font-size:12px;margin-left:7px}\n.hz .empty{color:#c3cad4;font-size:12.5px}\n.hz .dl{font-size:12px;color:#b45309}\n.legend{color:var(--dim);font-size:12px;margin-top:16px;line-height:2.1}\n.legend code{background:#eef1f5;padding:1px 5px;border-radius:4px;font-size:11.5px}\nfooter{margin-top:36px;color:var(--dim);font-size:11.5px;border-top:1px solid var(--line);padding-top:14px;line-height:1.9}\nfooter code{white-space:nowrap;background:#eef1f5;padding:1px 5px;border-radius:4px}\n"


def e(s):
    return H.escape(str(s))


SORT_ORDER = {"blocked": 0, "stalled": 1, "working": 2, "done": 3, "idle": 4}


def sorted_people(b):
    return sorted(b["people"], key=lambda p: (SORT_ORDER[p["status"]], -p["n_cards"], p["code"]))


def frag(p):
    """一行的可替换片段。

    实时更新推的就是这几串 HTML，前端只做 innerHTML 赋值——
    渲染逻辑只有 Python 这一份。让 JS 再实现一遍格式，
    网页和终端迟早会说出两种话，而管理看板一旦自相矛盾就没人信了。
    """
    chips = "".join(f'<span class="chip">{e(c)}</span>' for c in p["cards"]) \
        or '<span class="blank">—</span>'
    b0 = p["blockers"][0] if p["blockers"] else None
    if b0:
        rest = len(p["blockers"]) - 1
        pre = f'<span class="pct">被卡 {p["n_held"]} 张 · </span>' \
            if p["status"] in ("working", "stalled") else ""
        blocker = f'{pre}<b>{e(b0["who"])}</b>：{e(b0["what"])}'
        if rest:
            blocker += f'<span class="pct">　还有 {rest} 条</span>'
    else:
        blocker = '<span class="blank">—</span>'
    if p["outputs"]:
        cls = "zero" if p["landed"] == 0 else ("full" if p["landed"] == p["outputs"] else "")
        pct = f'<span class="num {cls}">{p["landed"]}/{p["outputs"]}</span>'
    else:
        pct = '<span class="blank">—</span>'
    badge = f'<span class="badge b-{p["status"]}"><i></i>{LABEL[p["status"]]}</span>'
    return {"badge": badge, "chips": chips, "blocker": blocker, "pct": pct, "next": e(p["next"])}


def payload(b):
    rows = []
    for p in sorted_people(b):
        rows.append({
            "code": p["code"], "status": p["status"], "frag": frag(p),
            "title": p["title"], "tier": p["tier"], "desc": p["desc"],
            "last_touch": p["last_touch"], "heartbeat": p["heartbeat"],
            "hb": hb_text(p["last_touch"], p["heartbeat"]),
            "waiting_on": p["waiting_on"], "blocking": p["blocking"], "next": p["next"],
            "cards": [{
                "id": c["id"], "state": c["state"], "date": c["date"], "goal": c["goal"],
                "why": c["why"], "stall_days": c["stall_days"], "landed": c["landed"],
                "outputs": c["outputs"], "is_gate": c["is_gate"],
                "blockers": c["blockers"], "files": c["files"], "history": c["history"],
            } for c in b["cards"] if c["owner"] == p["code"]],
        })
    return {
        "date": b["date"], "generated_at": b["generated_at"],
        "server_time": round(time.time(), 3), "stall_days": b["stall_days"],
        "kpi": b["kpi"], "rows": rows, "events": b["events"], "warns": b["warns"],
        "risks": b["risks"], "need": b["need"], "horizon": b["horizon"],
        "frag": sections(b),
    }


def sections(b):
    """会随数据变的那几块，全部由 Python 渲染成 HTML 片段。

    实时更新只替换片段，前端不重写任何格式——否则网页和终端迟早说出两种话，
    而管理看板一旦自相矛盾就没人信了。
    """
    need = b["need"]
    todo = ""
    if need:
        items = "".join(
            f'<li><b>{e(n["due"])}</b>　{e("、".join(n["agents"]))}　'
            f'<span class="chip">{e(n["card"])}</span><br>'
            + "".join(f'<span class="sub">· {e(i)}</span>' for i in n["items"])
            + "</li>"
            for n in need
        )
        todo = (f'<h2>需要你动作 · {len(need)} 项（同卡同人已合并）</h2>'
                f'<div class="todo"><ul>{items}</ul></div>')
    alerts = ""
    if b["warns"]:
        alerts += ('<div class="warn"><b>自检告警 · 看板可能说假话，先修这个</b>'
                   + "".join(f"<div>· {e(x)}</div>" for x in b["warns"]) + "</div>")
    if b.get("risks"):
        alerts += ('<div class="risk"><b>排期风险 · 数据没错，但会误期</b>'
                   + "".join(f"<div>· {e(x)}</div>" for x in b["risks"]) + "</div>")
    hz = ""
    if b.get("horizon"):
        rows_h = []
        for h in b["horizon"]:
            n = len(h["cards"])
            segs = "".join('<span class="seg"></span>' for _ in h["cards"])
            who = f'<span class="who">{e("、".join(h["people"]))}</span>' if h["people"] else ""
            if not n:
                segs = '<span class="empty">无交付</span>'
            dl = ""
            if h["human_deadlines"]:
                tot = sum(x["items"] for x in h["human_deadlines"])
                ags = sorted({a for x in h["human_deadlines"] for a in x["agents"]})
                dl = f'<span class="dl">待人 {tot} 项 · {"、".join(ags)}</span>'
            rows_h.append(
                f'<div class="row{" today" if h["is_today"] else ""}"><div class="d">'
                f'{md(h["date"])} 周{h["dow"]}{"　今天" if h["is_today"] else ""}'
                f'</div><div class="track">{segs}{who}</div><div>{dl}</div></div>')
        hz = f'<h2>未来 {len(b["horizon"])} 天负荷</h2><div class="hz">{"".join(rows_h)}</div>'
    if b.get("events"):
        ev = "".join(
            f'<div class="ev-row"><span class="ev-d">{e(str(x["date"])[5:])}</span>'
            f'<span class="ev-s s-{e(x["state"])}">{e(x["state"])}</span>'
            f'<span class="ev-c">{e(x["card"])}</span>'
            f'<span class="ev-o">{e(x["owner"])}</span>'
            f'<span class="ev-w">{e(x["why"])}</span></div>'
            for x in b["events"])
    else:
        ev = '<div class="ev-empty">还没有状态迁移记录</div>'
    return {"todo": todo, "alerts": alerts, "hz": hz, "ev": ev}


HB = {"live": "hb-live", "warm": "hb-warm", "cold": "hb-cold", "none": "hb-none"}


def rows_html(b):
    """初次渲染的行。实时更新时前端替换的是同一套 data-f 片段。"""
    out = []
    for p in sorted_people(b):
        f = frag(p)
        out.append(
            f'<tr data-code="{e(p["code"])}" data-status="{p["status"]}" '
            f'data-touch="{p["last_touch"] or ""}"><td class="who">{e(p["code"])}'
            f'<small>{e(p["title"])}</small></td><td>{f["badge"]}'
            f'<div class="hb {HB[p["heartbeat"]]}" data-hb>'
            f'{e(hb_text(p["last_touch"], p["heartbeat"]))}</div></td>'
            f'<td data-f="chips">{f["chips"]}</td>'
            f'<td data-f="blocker">{f["blocker"]}</td>'
            f'<td data-f="pct">{f["pct"]}</td>'
            f'<td data-f="next">{f["next"]}</td></tr>')
    return "".join(out)


LIVE_CSS = "\n.meta{display:flex;align-items:center;gap:9px;flex-wrap:wrap;color:var(--dim);font-size:12.5px}\n.meta .sep{color:#d8dde5}\n.conn{display:inline-flex;align-items:center;gap:6px;font-size:12px;font-weight:500;\npadding:2px 9px;border-radius:20px;background:#f3f4f6;color:#6b7280}\n.conn i{width:7px;height:7px;border-radius:50%;background:#9ca3af;display:inline-block}\n.conn.live{background:#ecfdf5;color:#047857}\n.conn.live i{background:#10b981;animation:pls 2s infinite}\n.conn.down{background:#fef2f2;color:#b91c1c}\n.conn.down i{background:#ef4444;animation:pls 1s infinite}\n@keyframes pls{0%{box-shadow:0 0 0 0 rgba(16,185,129,.55)}\n70%{box-shadow:0 0 0 6px rgba(16,185,129,0)}100%{box-shadow:0 0 0 0 rgba(16,185,129,0)}}\n#clock{font-variant-numeric:tabular-nums;color:#374151;font-weight:500}\n#fresh{color:var(--dim)}\n.statichint{background:#eef2ff;border:1px solid #c7d2fe;color:#3730a3;border-radius:8px;\npadding:9px 14px;font-size:12.5px;margin-top:14px}\n.statichint code{background:#e0e7ff;padding:1px 5px;border-radius:4px}\n.hint{font-weight:400;color:#a3acb9;font-size:11.5px;margin-left:8px;letter-spacing:0}\n.hb{font-size:11px;margin-top:3px;white-space:nowrap;font-variant-numeric:tabular-nums}\n.hb-live{color:#059669}.hb-warm{color:#6b7280}.hb-cold{color:#b45309}.hb-none{color:#c3cad4}\ntbody tr{cursor:pointer}\ntbody tr:hover{background:#fafcff}\ntbody tr[hidden]{display:none}\ntr.flash{animation:fl 1.5s ease-out}\n@keyframes fl{0%{background:#fef9c3}100%{background:transparent}}\n.kpi{cursor:pointer;transition:border-color .15s,box-shadow .15s}\n.kpi:hover{border-color:#c7d2fe}\n.kpi.on{border-color:#6366f1;box-shadow:0 0 0 3px rgba(99,102,241,.13)}\n.kpi.bump .n{animation:bmp .7s ease-out}\n@keyframes bmp{0%{transform:scale(1)}35%{transform:scale(1.2);color:#4f46e5}100%{transform:scale(1)}}\n.ev{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:4px 0;\nmax-height:330px;overflow:auto;font-size:12.5px}\n.ev-row{display:grid;grid-template-columns:52px 96px 146px 58px 1fr;gap:10px;\npadding:6px 14px;border-bottom:1px solid #f5f7fa;align-items:baseline}\n.ev-row:last-child{border-bottom:none}\n.ev-d{color:var(--dim);font-variant-numeric:tabular-nums}\n.ev-s{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:11.5px}\n.s-dispatched{color:#2563eb}.s-verified{color:#7c3aed}.s-accepted,.s-closed{color:#059669}\n.s-blocked,.s-rejected_card{color:#dc2626}.s-failed{color:#b91c1c}.s-planned{color:#6b7280}\n.ev-c{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:11.5px;color:#374151}\n.ev-o{color:#374151;font-weight:500}\n.ev-w{color:var(--dim);overflow:hidden;text-overflow:ellipsis;white-space:nowrap}\n.ev-empty{padding:14px;color:#c3cad4}\n.scrim{position:fixed;inset:0;background:rgba(17,24,39,.26);opacity:0;pointer-events:none;\ntransition:opacity .18s;z-index:40}\n.scrim.on{opacity:1;pointer-events:auto}\n.drawer{position:fixed;top:0;right:0;bottom:0;width:530px;max-width:93vw;background:var(--card);\nborder-left:1px solid var(--line);box-shadow:-8px 0 30px rgba(17,24,39,.12);\ntransform:translateX(102%);transition:transform .22s cubic-bezier(.4,0,.2,1);\nz-index:50;overflow:auto;padding:20px 22px 44px}\n.drawer.on{transform:none}\n.dr-head{display:flex;justify-content:space-between;align-items:flex-start;gap:12px;\nborder-bottom:1px solid var(--line);padding-bottom:12px}\n.dr-head b{font-size:16px}\n.dr-sub{color:var(--dim);font-size:12px;margin-top:3px}\n.dr-x{border:1px solid var(--line);background:#fff;border-radius:6px;width:26px;height:26px;\ncursor:pointer;color:var(--dim);font-size:12px;line-height:1;flex:0 0 auto}\n.dr-rel{margin-top:12px;font-size:12.5px;background:#eef2ff;color:#3730a3;\nborder-radius:8px;padding:8px 12px;line-height:1.7}\n.dr-next{margin-top:10px;font-size:12.5px;color:#374151}\n.dr-card{border:1px solid var(--line);border-radius:10px;padding:12px 14px;margin-top:12px}\n.dr-ct{display:flex;align-items:center;gap:8px}\n.st{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:11px;color:#6b7280}\n.dr-date{font-size:11.5px;color:var(--dim);margin-left:auto}\n.dr-goal{font-size:13px;margin-top:8px;color:#111827;line-height:1.65}\n.dr-why{font-size:12px;color:var(--dim);margin-top:4px}\n.dr-lab{font-size:11px;color:#a3acb9;letter-spacing:1px;margin:13px 0 5px}\n.dr-files{width:100%;border-collapse:collapse;font-size:11.5px}\n.dr-files td{padding:4px 6px;border-bottom:1px solid #f5f7fa;vertical-align:top}\n.dr-files tr:last-child td{border-bottom:none}\n.dr-m{white-space:nowrap;color:#374151;font-variant-numeric:tabular-nums;width:126px}\n.dr-ago{color:#a3acb9}\n.dr-sz{white-space:nowrap;color:var(--dim);width:82px;text-align:right}\n.dr-chg{display:inline-block;margin-left:6px;background:#ecfdf5;color:#047857;\nborder-radius:4px;padding:0 4px;font-size:10.5px}\n.dr-bl{margin:4px 0 0;padding-left:16px;font-size:12px;color:#7f1d1d;line-height:1.75}\n.dr-hist{margin:4px 0 0;padding-left:16px;font-size:11.5px;color:var(--dim);line-height:1.8}\n"
JS = "\n(function () {\n'use strict';\nvar $ = function (s) { return document.querySelector(s); };\nvar $$ = function (s) { return Array.prototype.slice.call(document.querySelectorAll(s)); };\nvar SNAP = JSON.parse(document.getElementById('snap').textContent);\nvar LIVE = location.protocol !== 'file:';\nvar cur = SNAP, prevFrag = {}, filter = null, openCode = null;\n\nfunction pad(n) { return (n < 10 ? '0' : '') + n; }\n\nfunction ago(ts) {\n  if (!ts) return null;\n  var d = Math.max(0, Date.now() / 1000 - ts);\n  if (d < 60) return Math.floor(d) + ' 秒前';\n  if (d < 3600) return Math.floor(d / 60) + ' 分钟前';\n  if (d < 86400) return Math.floor(d / 3600) + ' 小时前';\n  return Math.floor(d / 86400) + ' 天前';\n}\n\nfunction hbClass(ts) {\n  if (!ts) return 'hb-none';\n  var d = Date.now() / 1000 - ts;\n  return d <= 600 ? 'hb-live' : (d <= 86400 ? 'hb-warm' : 'hb-cold');\n}\n\n// 每秒只做三件事：走表、重算「多久没产出」、重算「数据多久没更新」。\n// 这三样都是真值，不是装饰——文件没变，心跳就一定会变冷。\nfunction tick() {\n  var n = new Date();\n  $('#clock').textContent = pad(n.getHours()) + ':' + pad(n.getMinutes()) + ':' + pad(n.getSeconds());\n  $$('tr[data-code]').forEach(function (tr) {\n    var ts = parseFloat(tr.getAttribute('data-touch') || '') || 0;\n    var box = tr.querySelector('[data-hb]');\n    if (!box) return;\n    box.className = 'hb ' + hbClass(ts);\n    box.textContent = ts ? ('● ' + ago(ts) + '有产出') : '○ 尚无产出';\n  });\n  if (cur && cur.server_time) $('#fresh').textContent = ago(cur.server_time) + '更新';\n}\n\nfunction setConn(kind, tip) {\n  var el = $('#conn');\n  if (!el) return;\n  el.className = 'conn ' + kind;\n  el.querySelector('b').textContent =\n    ({ live: '实时', static: '静态快照', down: '连接断开' })[kind] || kind;\n  if (tip) el.title = tip;\n}\n\nfunction esc(s) {\n  var d = document.createElement('div');\n  d.textContent = (s === null || s === undefined) ? '' : String(s);\n  return d.innerHTML;\n}\n\nfunction applyFrag(map) {\n  Object.keys(map).forEach(function (id) {\n    var el = document.getElementById(id);\n    if (el && el.innerHTML !== map[id]) el.innerHTML = map[id];\n  });\n}\n\nfunction applyFilter() {\n  $$('tr[data-code]').forEach(function (tr) {\n    tr.hidden = !!filter && tr.getAttribute('data-status') !== filter;\n  });\n  $$('[data-kpi]').forEach(function (el) {\n    var on = !!filter && el.getAttribute('data-status') === filter;\n    el.classList.toggle('on', on);\n  });\n}\n\nfunction apply(snap, animate) {\n  cur = snap;\n  Object.keys(snap.kpi).forEach(function (k) {\n    var box = document.querySelector('[data-kpi=\"' + k + '\"] [data-n]');\n    if (!box) return;\n    var v = String(snap.kpi[k]);\n    if (box.textContent !== v) {\n      box.textContent = v;\n      if (animate) {\n        var p = box.parentNode;\n        p.classList.add('bump');\n        setTimeout(function () { p.classList.remove('bump'); }, 700);\n      }\n    }\n  });\n  snap.rows.forEach(function (row) {\n    var tr = document.querySelector('tr[data-code=\"' + row.code + '\"]');\n    if (!tr) return;\n    var changed = animate && prevFrag[row.code] &&\n      JSON.stringify(prevFrag[row.code]) !== JSON.stringify(row.frag);\n    Object.keys(row.frag).forEach(function (k) {\n      var cell = tr.querySelector('[data-f=\"' + k + '\"]');\n      if (cell && cell.innerHTML !== row.frag[k]) cell.innerHTML = row.frag[k];\n    });\n    tr.setAttribute('data-status', row.status);\n    tr.setAttribute('data-touch', row.last_touch || '');\n    if (changed) {\n      tr.classList.add('flash');\n      setTimeout(function () { tr.classList.remove('flash'); }, 1500);\n    }\n    prevFrag[row.code] = row.frag;\n  });\n  applyFrag({ 'sec-todo': snap.frag.todo, 'sec-alerts': snap.frag.alerts,\n              'sec-hz': snap.frag.hz, 'ev': snap.frag.ev });\n  applyFilter();\n  if (openCode) openDrawer(openCode);\n  tick();\n}\n\nfunction openDrawer(code) {\n  var row = null;\n  cur.rows.forEach(function (r) { if (r.code === code) row = r; });\n  if (!row) return;\n  openCode = code;\n  try { history.replaceState(null, '', '#' + code); } catch (_) {}\n  var h = [];\n  h.push('<div class=\"dr-head\"><div><b>' + esc(row.code) + '</b>　' + esc(row.title) +\n         '<div class=\"dr-sub\">' + esc(row.tier) + '　·　心跳 ' + esc(row.hb) + '</div></div>' +\n         '<button class=\"dr-x\" onclick=\"wbClose()\">✕</button></div>');\n  var rel = [];\n  if (row.waiting_on.length) rel.push('在等 <b>' + esc(row.waiting_on.join('、')) + '</b> 交上游');\n  if (row.blocking.length) rel.push('卡着 <b>' + esc(row.blocking.join('、')) + '</b>');\n  if (rel.length) h.push('<div class=\"dr-rel\">' + rel.join('　·　') + '</div>');\n  h.push('<div class=\"dr-next\">下一步：' + esc(row.next) + '</div>');\n  if (!row.cards.length) h.push('<div class=\"dr-card\">没有派给他的卡。</div>');\n  row.cards.forEach(function (c) {\n    h.push('<div class=\"dr-card\"><div class=\"dr-ct\"><span class=\"chip\">' + esc(c.id) + '</span>' +\n           '<span class=\"st s-' + esc(c.state) + '\">' + esc(c.state) + '</span>' +\n           '<span class=\"dr-date\">' + esc(c.date) + (c.is_gate ? '　Gate 产物' : '') + '</span></div>');\n    if (c.goal) h.push('<div class=\"dr-goal\">' + esc(c.goal) + '</div>');\n    if (c.why) h.push('<div class=\"dr-why\">' + esc(c.why) + '</div>');\n    if (c.files.length) {\n      h.push('<div class=\"dr-lab\">产出 ' + (c.landed === null ? '—' : c.landed) + '/' + c.outputs + '</div>' +\n             '<table class=\"dr-files\">');\n      c.files.forEach(function (f) {\n        h.push('<tr><td>' + esc(f.path) + '</td><td class=\"dr-m\">' +\n               (f.exists ? esc(f.mtime_iso) + '<br><span class=\"dr-ago\">' + ago(f.mtime) + '</span>'\n                         : '<span class=\"blank\">未生成</span>') +\n               '</td><td class=\"dr-sz\">' +\n               (f.exists ? Math.max(1, Math.round(f.size / 1024)) + ' KB' : '') +\n               (f.changed ? '<span class=\"dr-chg\">已变</span>' : '') + '</td></tr>');\n      });\n      h.push('</table>');\n    }\n    if (c.blockers.length) {\n      h.push('<div class=\"dr-lab\">卡点</div><ul class=\"dr-bl\">');\n      c.blockers.forEach(function (b) {\n        h.push('<li>' + esc(b.who) + '：' + esc(b.what) +\n               (b.due && b.due !== '—' ? '（死线 ' + esc(b.due) + '）' : '') + '</li>');\n      });\n      h.push('</ul>');\n    }\n    if (c.history.length) {\n      h.push('<div class=\"dr-lab\">迁移</div><ol class=\"dr-hist\">');\n      c.history.forEach(function (x) {\n        h.push('<li>' + esc(x.date) + '　' + esc(x.state) + '　' + esc(x.why || '') + '</li>');\n      });\n      h.push('</ol>');\n    }\n    h.push('</div>');\n  });\n  $('#drawer').innerHTML = h.join('');\n  $('#drawer').classList.add('on');\n  $('#scrim').classList.add('on');\n}\n\nwindow.wbClose = function () {\n  openCode = null;\n  $('#drawer').classList.remove('on');\n  $('#scrim').classList.remove('on');\n  try { history.replaceState(null, '', location.pathname + location.search); } catch (_) {}\n};\n\n// 深链：#OPS 直接打开那个人。贴给别人一句「看 OPS」比截图管用。\nfunction fromHash() {\n  var h = (location.hash || '').replace(/^#/, '').trim().toUpperCase();\n  if (h) openDrawer(h); else window.wbClose();\n}\nwindow.addEventListener('hashchange', fromHash);\n\nfunction connect() {\n  if (!LIVE) {\n    setConn('static', '静态文件没有数据源；用 python3 assets/serve_board.py 起服务即可实时');\n    $('#statichint').hidden = false;\n    return;\n  }\n  if (!window.EventSource) { setConn('down', '浏览器不支持 EventSource'); return; }\n  var es = new EventSource('/api/stream');\n  es.addEventListener('hello', function (e) {\n    var d = {};\n    try { d = JSON.parse(e.data); } catch (_) {}\n    setConn('live', '服务端每 ' + (d.poll || 1.5) + ' 秒查一次数据源，变了才推');\n  });\n  es.addEventListener('snapshot', function (e) {\n    try { apply(JSON.parse(e.data), true); } catch (_) {}\n    setConn('live');\n  });\n  es.onerror = function () {\n    setConn('down', '服务没起来、已停止，或网络断了；EventSource 会自动重连');\n  };\n}\n\n$$('tr[data-code]').forEach(function (tr) {\n  tr.addEventListener('click', function () { openDrawer(tr.getAttribute('data-code')); });\n});\n$('#scrim').addEventListener('click', function () { window.wbClose(); });\ndocument.addEventListener('keydown', function (e) {\n  if (e.key === 'Escape') window.wbClose();\n});\n$$('[data-kpi]').forEach(function (el) {\n  el.addEventListener('click', function () {\n    var s = el.getAttribute('data-status');\n    if (!s) return;\n    filter = (filter === s) ? null : s;\n    applyFilter();\n  });\n});\n\napply(SNAP, false);\nsetInterval(tick, 1000);\ntick();\nfromHash();\nconnect();\n})();\n"


def render_html(b):
    k = b["kpi"]
    sec = sections(b)
    snap = json.dumps(payload(b), ensure_ascii=False).replace("</", "<\\/")
    html = ("<!DOCTYPE html>\n<html lang=\"zh-CN\"><head><meta charset=\"utf-8\">\n<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">\n<title>执行看板 · " + f'{b["date"]}' + "</title>\n<style>" + f'{CSS}')
    html += LIVE_CSS
    cls = ("done" if k["outputs"] and k["landed"] == k["outputs"]
           else ("block" if k["landed"] == 0 else "stall"))
    html += "".join([
        "</style></head>\n<body><div class=\"wrap\">\n<header><h1>执行看板</h1>\n<div class=\"meta\">\n<span class=\"conn static\" id=\"conn\"><i></i><b>静态快照</b></span>\n<span class=\"sep\">·</span><span id=\"clock\">--:--:--</span><span id=\"fresh\">—</span>\n<span class=\"sep\">·</span><span>数据日 ",
        f'{b["date"]}',
        "　生成 ",
        f'{b["generated_at"]}',
        "</span>\n<span class=\"sep\">·</span><span>",
        f'{len(b["people"])}',
        " 人 / ",
        f'{len(b["cards"])}',
        " 张卡　停滞阈值 ",
        f'{b["stall_days"]}',
        " 天</span>\n</div></header>\n\n<div class=\"statichint\" id=\"statichint\" hidden>\n这是静态快照，数据不会自己更新。要看实时的：终端跑\n<code>python3 assets/serve_board.py</code>，再打开它给出的地址。\n</div>\n\n<div class=\"kpis\">\n<div class=\"kpi work\" data-kpi=\"working\" data-status=\"working\" title=\"点一下只看在干的人\"><div class=\"n\" data-n>",
        f'{k["working"]}',
        "</div><div class=\"l\">在干</div></div>\n<div class=\"kpi stall\" data-kpi=\"stalled\" data-status=\"stalled\" title=\"点一下只看停滞的人\"><div class=\"n\" data-n>",
        f'{k["stalled"]}',
        "</div><div class=\"l\">停滞（派发超期）</div></div>\n<div class=\"kpi block\" data-kpi=\"held_cards\" data-status=\"blocked\" title=\"点一下只看被卡的人\"><div class=\"n\" data-n>",
        f'{k["held_cards"]}',
        "</div><div class=\"l\">被卡的卡（",
        f'{k["held_people"]}',
        " 人无其他活）</div></div>\n<div class=\"kpi idle\" data-kpi=\"idle\" data-status=\"idle\" title=\"点一下只看空闲的人\"><div class=\"n\" data-n>",
        f'{k["idle"]}',
        "</div><div class=\"l\">空闲</div></div>\n<div class=\"kpi ",
        cls,
        "\" data-kpi=\"landed\"><div class=\"n\" data-n>",
        f'{k["landed"]}',
        "/",
        f'{k["outputs"]}',
        "</div><div class=\"l\">已交 / 应交</div></div>\n</div>\n<div id=\"sec-todo\">",
        sec["todo"],
        "</div>\n\n<h2>逐人状态 · 按「谁最需要处理」排序<span class=\"hint\">点一行看细节</span></h2>\n<table><thead><tr><th style=\"width:118px\">员工</th><th style=\"width:108px\">状态 / 产出心跳</th>\n<th style=\"width:148px\">手上的卡</th><th>当前卡点</th><th style=\"width:66px\">已交</th>\n<th style=\"width:296px\">下一步</th></tr></thead>\n<tbody>",
        rows_html(b),
        "</tbody></table>\n<div id=\"sec-alerts\">",
        sec["alerts"],
        "</div>\n<div id=\"sec-hz\">",
        sec["hz"],
        "</div>\n\n<h2>事件流 · 状态迁移<span class=\"hint\">新的在前，只到日（history 不记时刻）</span></h2>\n<div class=\"ev\" id=\"ev\">",
        sec["ev"],
        "</div>\n\n<div class=\"legend\">\n判据：<b>在干</b>=有已派发的卡且未超 ",
        f'{b["stall_days"]}',
        " 天；<b>停滞</b>=派发超过 ",
        f'{b["stall_days"]}',
        " 天且产出零变化；\n<b>被卡</b>=只有 blocked 卡、自己没有在手的活；<b>已交付</b>=全部卡验收/关闭；<b>空闲</b>=一张卡都没有。<br>\n产出心跳：取该人所有产出文件的<b>最新 mtime</b>。≤10 分钟 <code>刚有产出</code>，≤24 小时 <code>24 小时内</code>，\n更久 <code>超过 24 小时</code>，无产出文件 <code>○</code>。心跳不是「页面在刷新」——页面每秒都在刷，\n但文件没变就说明活停了，这两件事必须分开。<br>\n卡点归因：<code>signer 待填</code>→人（AIP）；<code>依赖未验收</code>→上游卡的 owner；\n<code>blocked_by 非空</code>→unblock_owner。未到执行日不算卡点，那是排期不是阻塞。<br>\n「已交」= 派发之后产出指纹变了的件数 / 应交件数。文件本来就在不算交付——\n基线表 xlsx 既是输入又是输出，按「存在」算会把没动过的卡显示成已交。\n</div>\n\n<footer>数据源：docs/orchestration/state.json（编排状态机）+ docs/taskcards/*.md（卡定义）+ agents/*.md（角色）。\n本页只读，不写状态；状态推进归 orchestrator.py cycle。<br>\n静态：<code>python3 assets/board.py --html</code>　｜　实时：<code>python3 assets/serve_board.py</code>\n（SSE 推送，数据源一变就推，不用轮询整页）</footer>\n</div>\n\n<div class=\"scrim\" id=\"scrim\"></div>\n<aside class=\"drawer\" id=\"drawer\"></aside>\n<script id=\"snap\" type=\"application/json\">",
    ])
    html += snap
    html += "</script>\n<script>"
    html += JS
    html += "</script>\n</body></html>"
    return html


def main():
    td = today()
    b = collect(td)
    if flag("--json"):
        print(json.dumps(b, ensure_ascii=False, indent=1))
        return 1 if b["warns"] else 0
    print(render_text(b))
    if flag("--html"):
        out = pathlib.Path(arg("--out", str(O.orch_dir() / "board.html")))
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(render_html(b), encoding="utf-8")
        print(f"\nHTML 看板 → {out}")
    return 1 if b["warns"] else 0


if __name__ == "__main__":
    sys.exit(main())
