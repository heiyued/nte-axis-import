"""Compare matching sessions in the current ok-nte log against local plans."""
import argparse
import json
import re
from pathlib import Path
from axis import NAMESPACE, root_of


def expected(plan):
    return [(who, op) for who, steps in plan["turns"] for op, _, note in steps
            if not (who == "达芙蒂尔" and op == "A" and "自动释放" in note)]


def sessions(lines, plans):
    active = None
    for row in lines:
        if "combat session started" in row or "战力云未匹配阵容" in row:
            active = None
        start = re.search(r"战力云 ([AB]) 队 (.+)", row)
        if start:
            active = None
            key = start[1]
            if key not in plans or start[2].strip() != " / ".join(plans[key]["slots"]):
                continue
            active = dict(key=key, time=row[:19], events=[], tail=[], ended=False)
            yield active
        if not active:
            continue
        event = re.search(r"战力云 (\S+) (E|A|Q2?|Z|ARC|RX) (执行|未就绪或未确认)", row)
        if event or "战力云切换 " in row:
            active["tail"].clear()
        if event:
            active["events"].append(event.groups())
        detail = re.search(r"Cloud(?:auto|[AB])([1-4]):(click_ultimate end|ultimate unfreeze cause cd changed)", row)
        if detail:
            slot = int(detail[1]) - 1
            active["tail"].append((plans[active["key"]]["slots"][slot], detail[2]))
        if "Out of combat" in row:
            active["ended"] = True
            active = None


def report(run, plan):
    steps = expected(plan)
    events = run["events"]
    seq = [e[:2] for e in events]
    n = len(steps)
    rounds = [events[i:i+n] for i in range(len(seq)-n+1) if seq[i:i+n] == steps] if n else []
    done = sum(all(status == "执行" for _, _, status in cycle) for cycle in rounds)
    print(run["key"], run["time"], "动作记录", len(events), "顺序完整", len(rounds),
          "每步均报告执行", done, "已脱战" if run["ended"] else "未见脱战记录")
    print(" → ".join(who+op+("✓" if status == "执行" else "×") for who, op, status in events[-32:]))
    if n and run["ended"] and run["tail"]:
        pos = len(seq) % n
        who, op = steps[pos]
        if (op in ("Q", "Q2") and (not pos or seq[-pos:] == steps[:pos])
                and (who, "click_ultimate end") in run["tail"]):
            print(who, op, "底层已发出，上层未记完成",
                  "检测到冷却变化" if (who, "ultimate unfreeze cause cd changed") in run["tail"] else "")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", required=True)
    parser.add_argument("--plans", type=Path, help="override plans.json for an existing installation")
    args = parser.parse_args()
    root = root_of(args.work)
    source = args.plans or root / "external_chars" / NAMESPACE / "plans.json"
    plans = json.loads(source.read_text(encoding="utf-8-sig"))
    with (root.parent.parent / "logs/ok-script.log").open(encoding="utf8", errors="replace") as stream:
        runs = list(sessions(stream, plans))
    for key, plan in plans.items():
        recent = [r for r in runs if r["key"] == key][-3:]
        if not recent:
            print(key, "当前日志无匹配记录")
        for run in recent:
            report(run, plan)
    print("按队名和站位匹配。请核对时间，历史同阵容可能使用过其他轴。执行不代表命中。")


if __name__ == "__main__":
    main()
