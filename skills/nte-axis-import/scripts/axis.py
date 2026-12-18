"""Offline NTETools importer for ok-nte schema 9. No network or input automation."""
import argparse
import base64
import json
import math
import re
import shutil
import tempfile
import uuid
from pathlib import Path
from urllib.parse import unquote, urlsplit

HERE = Path(__file__).resolve().parent
NAMESPACE = "nteaxis"
PREFIX = "preset_nteaxis_"
FLAGS = ("长按", "四段", "强化", "中E", "强E", "自动释放")
ALIASES = {"普攻":"A", "普通攻击":"A", "技能":"E", "终结技":"Q",
           "大招":"Q", "重击":"Z", "弧盘":"ARC"}
GROUPS = {
    "BLUE": "fadiya=法帝娅 haniya=哈尼娅 nixia=妮夏",
    "GREEN": "bohe=薄荷 jiuyuan=九原 lingke=灵可 nanali=娜娜莉 yiluoyi=伊洛伊",
    "PURPLE": "anhunqu=安魂曲 dafudier=达芙蒂尔 exe=Exe",
    "RED": "adele=阿德勒 baizang=白藏 canhong=残虹 zaowu=早雾",
    "WHITE": "guiermu=曳尔沐 ling1=零 ling2=零 xiaozhi=小吱 xun=浔 zhenhong=真红",
    "YELLOW": "mingyinlin=明音凛 you=翳",
}
ROLES = {pair.split("=")[0]: [pair.split("=")[1], color]
         for color, pairs in GROUPS.items() for pair in pairs.split()}


def check(condition, message):
    if not condition:
        raise ValueError(message)


def load_source(path):
    text = Path(path).read_text(encoding="utf-8-sig").strip()
    if text.startswith("https://"):
        url = urlsplit(text)
        check(url.hostname in ("ntetools.com", "www.ntetools.com")
              and url.path.rstrip("/") == "/skilleasy" and url.fragment.startswith("lp="),
              "只识别单线工具的 #lp= 链接")
        value = unquote(url.fragment[3:])
        text = base64.b64decode(value + "=" * (-len(value) % 4),
                                altchars=b"-_", validate=True).decode("utf8")
    return json.loads(text)


def convert(doc, order, roles):
    roster = doc["roster"]
    check(isinstance(roster, list) and len(roster) == len(set(roster)) == 4,
          "需要四个不同的网页角色 ID")
    for k in roster:
        check(k in roles, f"未知角色 {k!r}，请在 --roles 中提供映射")
        name, color = roles[k]
        check(re.fullmatch(r"[a-zA-Z0-9\u3400-\u9fff·]{1,24}", name) and color in GROUPS,
              "姓名或元素无效")
    names = {k: roles[k][0] for k in roster}
    slots = [names.get(s.strip(), s.strip()) for s in order.replace("，", ",").split(",")]
    check(len(slots) == len(set(slots)) == 4 and set(slots) == set(names.values()),
          "游戏 1–4 号位和导出阵容不一致")
    by_name = {n: roles[k][1] for k, n in names.items()}
    turns = []
    blocks = [b for b in doc["blocks"] if b["lane"] != "total"]
    for b in sorted(blocks, key=lambda b: (float(b["start"]), b["lane"] != "role")):
        start = float(b["start"])
        check(math.isfinite(start) and start >= 0, "时间无效")
        who = names[b["roleId"]]
        if b["lane"] == "role":
            if not turns or turns[-1][0] != who:
                turns.append([who, []])
            continue
        check(b["lane"] == "skill", "未知轨道")
        if not turns:
            turns.append([who, []])
        check(turns[-1][0] == who, f"{start}s 技能与当前角色不一致")
        op = b["name"].strip().upper()
        op = "RX" if b.get("kind") == "reaction" else ALIASES.get(op, op)
        check(op in ("A", "E", "Q", "Q2", "Z", "ARC", "RX"), f"{start}s 未知技能")
        dur = float(b["dur"])
        check(math.isfinite(dur) and 0 < dur <= 15, f"{start}s 技能时长异常")
        text = b.get("desc", "") + " " + b.get("note", "")
        flags = " ".join(tag for tag in FLAGS if tag in text)
        turns[-1][1].append([op, dur, flags])
    check(turns and all(actions for _, actions in turns), "无技能或存在空白换人")
    return dict(slots=slots, colors=[by_name[n] for n in slots], turns=turns)


def root_of(work):
    p = Path(work).resolve()
    if (p / "data/apps/ok-nte/working").is_dir():
        p = p / "data/apps/ok-nte/working"
    root = p / "user_data/custom_chars"
    check((root / "db.json").is_file(), "未找到角色库，请先初始化角色中心")
    return root


def build(db, plans, out, activate=False):
    check(db["schema_version"] == 9, "仅适配角色库 schema 9")
    presets, chars = db["team_presets"], db["characters"]
    owned = {PREFIX + k for k in ("auto", "A", "B")}
    current = [p["id"] for p in presets if p.get("is_fixed")]
    check(len(current) <= 1, "已有多个固定队，请先核对")
    if current and current[0] not in owned and not activate:
        raise ValueError("存在其他固定方案，若要保留它并切换固定选项，请使用 --activate")
    presets[:] = [p for p in presets if p["id"] not in owned]
    for p in presets:
        p["is_fixed"] = False
    out.mkdir()
    shutil.copyfile(HERE / "_axis.py", out / "_axis.py")
    (out / "plans.json").write_text(json.dumps(plans, ensure_ascii=False, indent=2), encoding="utf8")
    for key in ["auto", *plans]:
        people = plans[key]["slots"] if key != "auto" else [""] * 4
        label = "战力云 · 自动识别" if key == "auto" else "战力云 " + key + " · " + " ".join(people)
        while any(p.get("name") == label for p in presets):
            label += "_2"
        slots = []
        for pos, name in enumerate(people, 1):
            cid = ""
            if name:
                matches = [i for i, c in chars.items()
                           if c["name"].replace("哈妮娅", "哈尼娅") == name]
                check(len(matches) <= 1, f"同名记录冲突 {name}")
                if matches:
                    cid = matches[0]
                else:
                    cid = "char_" + uuid.uuid4().hex
                    chars[cid] = dict(name=name, impl_id="", feature_ids=[])
            stem = key + str(pos)
            caption = f"{key} {name}" if name else f"{pos}号 自动识别"
            body = ("from ._axis import AxisChar\n\n"
                    f"class Cloud{stem}(AxisChar):\n    cn_name = {caption!r}\n"
                    f"    fixed_axis = {key!r}\n    axis_name = {name!r}\n")
            if name:
                body += "    element = AxisChar.ElementType." + plans[key]["colors"][pos-1] + "\n"
            compile(body, stem, "exec")
            (out / (stem + ".py")).write_text(body, encoding="utf8")
            slots.append(dict(char_id=cid, impl_id=f"external:{NAMESPACE}/{stem.lower()}"))
        presets.append(dict(id=PREFIX + key, name=label, slots=slots, is_fixed=key == "auto"))


def install(root, before, db, package):
    path = root / "db.json"
    external = root / "external_chars"
    target = external / NAMESPACE
    check(all(not p.is_symlink() and p.resolve() == p for p in
              (root.parent, root, path, external, target)), "目标包含链接或重定向")
    if target.exists():
        check((target / "plans.json").is_file() and
              any(x["id"] == PREFIX+"auto" for x in json.loads(before)["team_presets"]),
              "已有同名目录，拒绝覆盖")
    external.mkdir(exist_ok=True)
    backup = Path(tempfile.mkdtemp(prefix="backup-nteaxis-", dir=root))
    draft = backup / "next.json"
    draft.write_text(json.dumps(db, ensure_ascii=False, indent=2), encoding="utf8")
    (backup / "db.json").write_bytes(before)
    new = backup / "package"
    shutil.copytree(package, new)
    check(path.read_bytes() == before, "角色库已被修改，请重新预览")
    if target.exists():
        target.rename(backup / NAMESPACE)
    try:
        new.rename(target)
        check(path.read_bytes() == before, "角色库已被修改")
        draft.replace(path)
    except BaseException:
        if not new.exists() and target.exists():
            target.rename(backup / "failed")
        if (backup / NAMESPACE).exists():
            (backup / NAMESPACE).rename(target)
        raise
    print("本地备份", backup)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", required=True, help="ok-nte root or working directory")
    parser.add_argument("--team", nargs=2, action="append", required=True, metavar=("FILE", "SLOTS"))
    parser.add_argument("--roles", help="local JSON mapping web ID to [name, color]")
    parser.add_argument("--activate", action="store_true", help="switch from an unrelated fixed preset")
    parser.add_argument("--apply", action="store_true", help="write changes with backup after closing ok-nte")
    args = parser.parse_args()
    check(len(args.team) <= 2, "最多两队")
    roles = ROLES.copy()
    if args.roles:
        roles.update(json.loads(Path(args.roles).read_text(encoding="utf-8-sig")))
    plans = {}
    for key, (file, order) in zip("AB", args.team):
        p = plans[key] = convert(load_source(file), order, roles)
        print(key, "站位", " / ".join(p["slots"]), p["colors"])
        for name, actions in p["turns"]:
            print(" ", name, " ".join(op + (f"({flag})" if flag else "") for op, _, flag in actions))
    check(len(set(tuple(p["colors"]) for p in plans.values())) == len(plans),
          "两队元素顺序相同，请调整站位或只导入一队")
    root = root_of(args.work)
    before = (root / "db.json").read_bytes()
    db = json.loads(before)
    check(db.get("schema_version") == 9, "仅适配角色库 schema 9")
    if "B" not in plans and any(p["id"] == PREFIX+"B" for p in db["team_presets"]):
        raise ValueError("已有 B 队，请同时提供两队，避免移除原方案")
    with tempfile.TemporaryDirectory() as tmp:
        package = Path(tmp) / NAMESPACE
        build(db, plans, package, args.activate)
        if args.apply:
            install(root, before, db, package)
        else:
            print("预览完成。未写入 ok-nte。")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, KeyError, TypeError, AttributeError) as exc:
        raise SystemExit(f"导入中止：{exc}")
