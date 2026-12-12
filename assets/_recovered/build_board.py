# -*- coding: utf-8 -*-
"""用 17:42 的 board.pyc 作基准，生成新的 assets/board.py。

为什么要有这个脚本：
  12-11 21:37 之后源码丢失，只剩字节码。硬抄 7500 行反汇编不可靠，
  所以拆成两件事——**逻辑我自己写，长字符串按索引原样搬运**。
  长字符串（CSS / LIVE_CSS / JS / HTML 骨架 / 分割线）一旦手打就会有
  一两个空格或引号的偏差，看板不会报错，只会慢慢变得不一样。

用法：python3 assets/_recovered/build_board.py
"""
import json
import marshal
import pathlib
import types

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent
PYC = ROOT / "__pycache__" / "board.cpython-313.pyc"
OUT = ROOT / "board.py"

co = marshal.loads(PYC.read_bytes()[16:])


def find(c, name):
    if c.co_name == name:
        return c
    for k in c.co_consts:
        if isinstance(k, types.CodeType):
            r = find(k, name)
            if r:
                return r
    return None


def lit(fn, idx):
    """取某个函数第 idx 个常量（co_consts 原始下标），返回可直接嵌进源码的字面量文本。"""
    f = find(co, fn) if fn != "<module>" else co
    if f is None:
        raise SystemExit(f"找不到函数 {fn}")
    if idx >= len(f.co_consts):
        raise SystemExit(f"{fn} 只有 {len(f.co_consts)} 个常量，取不到第 {idx} 个")
    v = f.co_consts[idx]
    if not isinstance(v, str):
        raise SystemExit(f"{fn} 第 {idx} 个常量不是字符串，是 {type(v).__name__}")
    return json.dumps(v, ensure_ascii=False)


TOKENS = {
    # 模块级
    "<MODDOC>": lit("<module>", 0),
    "<CSS>": lit("<module>", 38),
    "<LIVECSS>": lit("<module>", 54),
    "<JS>": lit("<module>", 55),
    # render_html 骨架：按 coalesce 后的常量序号逐一取，不做任何合并
    # （合并过一次：把「张卡…停滞阈值」和「statichint…」粘成一段，
    #   结果 header 里的 date/generated_at/人数/卡数全丢，页面显示「数据日 0 天」）
    "<RC06>": lit("render_html", 6),
    "<RC08>": lit("render_html", 8),
    "<RC10>": lit("render_html", 10),
    "<RC11>": lit("render_html", 11),
    "<RC13>": lit("render_html", 13),
    "<RC15>": lit("render_html", 15),
    "<RC17>": lit("render_html", 17),
    "<RC19>": lit("render_html", 19),
    "<RC21>": lit("render_html", 21),
    "<RC23>": lit("render_html", 23),
    "<RC25>": lit("render_html", 25),
    "<RC27>": lit("render_html", 27),
    "<RC29>": lit("render_html", 29),
    "<RC36>": lit("render_html", 36),
    "<RC37>": lit("render_html", 37),
    "<RC38>": lit("render_html", 38),
    "<RC40>": lit("render_html", 40),
    "<RC41>": lit("render_html", 41),
    "<RC43>": lit("render_html", 43),
    "<RC45>": lit("render_html", 45),
    "<RC47>": lit("render_html", 47),
    "<RC48>": lit("render_html", 48),
    "<RC49>": lit("render_html", 49),
    "<RC50>": lit("render_html", 50),
    "<RC51>": lit("render_html", 51),
    # render_text 里对空白敏感的少数几处
    "<SEP_EQ>": lit("render_text", 2),
    "<SEP_DASH2>": lit("render_text", 31),
    "<SEP_DASH3>": lit("render_text", 95),
    "<HZ_TITLE>": lit("render_text", 67),
    "<NEED_HDR>": lit("render_text", 87),
    "<NEED_ITEM>": lit("render_text", 94),
    "<WARN_HDR>": lit("render_text", 97),
    "<RISK_HDR>": lit("render_text", 100),
    "<IDLE_SUF>": lit("render_text", 103),
}

TEMPLATE = '''# -*- coding: utf-8 -*-
__doc__ = <MODDOC>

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
        m = re.search(r"^#\\s+(.+)$", txt, re.M)
        tier = re.search(r"层级[：:]\\s*(\\S+)", txt)
        out[f.stem.upper()] = {
            "title": (m.group(1).strip() if m else f.stem),
            "desc": str(fm.get("description", "")).split("；")[0],
            "tier": (tier.group(1) if tier else "—"),
        }
    return out


def _post_name(signer, owner):
    """From placeholder text recover which name is missing: 运营负责人（姓名待填）→ 运营负责人"""
    m = re.search(r"待填[：:]\\s*([^（）()]+?)(?:姓名)?[）)]?$", signer)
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
    L.append(<SEP_EQ>)
    L.append(f'执行看板 · {b["date"]}　生成 {b["generated_at"]}　{len(b["people"])} 人 / '
             f'{len(b["cards"])} 张卡　停滞阈值 {b["stall_days"]} 天')
    L.append(<SEP_EQ>)
    L.append(f'在干 {k["working"]} 人　停滞 {k["stalled"]} 人　被卡 {k["held_cards"]} 张卡（'
             f'{k["held_people"]} 人无其他活）　空闲 {k["idle"]} 人　｜　已交 '
             f'{k["landed"]}/{k["outputs"]} 件　待人动作 {k["need_human"]} 项')
    L.append(<SEP_DASH2>)
    L.append(pad("员工", 8) + pad("状态", 8) + pad("卡", 4) + pad("已交", 5)
             + pad("卡点（含被卡卡）", 40) + "下一步")
    L.append(<SEP_DASH2>)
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
    L.append(<SEP_DASH2>)
    if b.get("horizon"):
        L.append(<HZ_TITLE>.format(len(b["horizon"])))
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
        L.append(<SEP_DASH2>)
    if b["need"]:
        L.append(f'需要人动作 {len(b["need"])}{<NEED_HDR>}')
        for n in b["need"]:
            who = "、".join(n["agents"])
            L.append(f'  · {n["due"]}　{who:8s} {n["card"]}')
            for it in n["items"]:
                L.append(f'{<NEED_ITEM>}{it}')
        L.append(<SEP_DASH3>)
    if b["warns"]:
        L.append(<WARN_HDR>)
        for x in b["warns"]:
            L.append(f"  ! {x}")
        L.append(<SEP_DASH2>)
    if b.get("risks"):
        L.append(<RISK_HDR>)
        for x in b["risks"]:
            L.append(f"  ! {x}")
        L.append(<SEP_DASH2>)
    idle = [p["code"] for p in b["people"] if p["status"] == "idle"]
    if idle:
        L.append(f'空闲 {len(idle)} 人：{"、".join(idle)}{<IDLE_SUF>}')
    return "\\n".join(L)


CSS = <CSS>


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
    chips = "".join(f'<span class="chip">{e(c)}</span>' for c in p["cards"]) \\
        or '<span class="blank">—</span>'
    b0 = p["blockers"][0] if p["blockers"] else None
    if b0:
        rest = len(p["blockers"]) - 1
        pre = f'<span class="pct">被卡 {p["n_held"]} 张 · </span>' \\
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


LIVE_CSS = <LIVECSS>
JS = <JS>


def render_html(b):
    k = b["kpi"]
    sec = sections(b)
    snap = json.dumps(payload(b), ensure_ascii=False).replace("</", "<\\\\/")
    html = (<RC06> + f'{b["date"]}' + <RC08> + f'{CSS}')
    html += LIVE_CSS
    cls = ("done" if k["outputs"] and k["landed"] == k["outputs"]
           else ("block" if k["landed"] == 0 else "stall"))
    html += "".join([
        <RC10>,
        f'{b["date"]}',
        <RC11>,
        f'{b["generated_at"]}',
        <RC13>,
        f'{len(b["people"])}',
        <RC15>,
        f'{len(b["cards"])}',
        <RC17>,
        f'{b["stall_days"]}',
        <RC19>,
        f'{k["working"]}',
        <RC21>,
        f'{k["stalled"]}',
        <RC23>,
        f'{k["held_cards"]}',
        <RC25>,
        f'{k["held_people"]}',
        <RC27>,
        f'{k["idle"]}',
        <RC29>,
        cls,
        <RC36>,
        f'{k["landed"]}',
        <RC37>,
        f'{k["outputs"]}',
        <RC38>,
        sec["todo"],
        <RC40>,
        rows_html(b),
        <RC41>,
        sec["alerts"],
        <RC43>,
        sec["hz"],
        <RC45>,
        sec["ev"],
        <RC47>,
        f'{b["stall_days"]}',
        <RC48>,
        f'{b["stall_days"]}',
        <RC49>,
    ])
    html += snap
    html += <RC50>
    html += JS
    html += <RC51>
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
        print(f"\\nHTML 看板 → {out}")
    return 1 if b["warns"] else 0


if __name__ == "__main__":
    sys.exit(main())
'''


def main():
    src = TEMPLATE
    # 长令牌先替换：否则 <H1> 会把 <H10>/<H15> 的前缀吃掉
    for k in sorted(TOKENS, key=len, reverse=True):
        src = src.replace(k, TOKENS[k])
    left = [t for t in TOKENS if t in src]
    if left:
        raise SystemExit(f"还有未替换的占位符：{left}")
    OUT.write_text(src, encoding="utf-8")
    print(f"已写出 {OUT}（{src.count(chr(10)) + 1} 行）")


if __name__ == "__main__":
    main()
