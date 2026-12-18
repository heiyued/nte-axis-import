"""战力云循环。队伍识别、切人确认和按键均使用 ok-nte 的接口。"""
import json
from pathlib import Path
from src.char.BaseChar import BaseChar, Element
from src.char.Akane import Akane
from src.char.Elyms import Elyms
from src.combat.planner.types import SwitchDecision

PLANS = json.loads(Path(__file__).with_name("plans.json").read_text(encoding="utf8"))


def identify(chars):
    if len(chars) != 4:
        return None
    fixed = {getattr(c, "fixed_axis", None) for c in chars}
    if len(fixed) != 1:
        return None
    key = fixed.pop()
    if key in PLANS:
        return key if [c.axis_name for c in chars] == PLANS[key]["slots"] else None
    if key != "auto":
        return None
    seen = [c.element.name for c in chars]
    matches = [k for k, p in PLANS.items()
               if sum(a == b for a,b in zip(seen, p["colors"])) >= 3
               and all(a == "DEFAULT" or a == b for a,b in zip(seen, p["colors"]))]
    return matches[0] if len(matches) == 1 else None


class AxisChar(BaseChar):
    fixed_axis = "auto"
    axis_name = ""
    element = Element.DEFAULT
    _first_q = False

    @property
    def ultimate_freeze_wait(self):
        return 1.5 if self.axis_name == "明音凛" and not self._first_q else None

    def _step(self, op, duration, note):
        who = self.axis_name
        if op == "A":
            seconds = 2.4 if "四段" in note else duration
            self.continues_normal_attack(seconds)
            return True
        if op == "Z":
            self.heavy_attack(duration)
            return True
        if op == "ARC":
            self.click_arc()
            return True
        if op == "RX":
            # 环合由切人触发。进场动画已在 perform 中等待。
            return self.has_intro
        if op in ("Q", "Q2"):
            if not self.task.combat_session.use_ultimate:
                return False
            if op == "Q2":
                if not self._first_q:
                    return False
                self.task.wait_until(self.ultimate_available, post_action=self.click_with_interval,
                                     time_out=2.8)
            ok = self.click_ultimate(send_click=False, wait_if_no_cd=0.45)
            self._first_q = bool(ok and op == "Q")
            if ok:
                self.sleep(0.22)
            return ok
        if op != "E":
            raise ValueError(op)
        if who == "曳尔沐" and ("中E" in note or "强E" in note):
            stage = 2 if "强E" in note else 1
            ready = lambda: (Elyms.get_stage(self) == stage and self.skill_available()
                             and Elyms.is_special_skill(self))
            if not self.task.wait_until(ready, post_action=self.click_with_interval, time_out=3):
                return False
        if who == "明音凛" and "强化" in note:
            if not self.task.wait_until(lambda: self.skill_available() and bool(Akane.find_skill_2(self)),
                                        post_action=self.click_with_interval, time_out=3.5):
                return False
        hold = 0.35 if "长按" in note else 0.05
        if who == "明音凛":
            hold = 0.01 if "强化" in note or getattr(self.task, "_boss_fight", False) else 0.3
        ok = self.click_skill(down_time=hold, post_sleep=0.28, send_click=False)
        if ok and who == "曳尔沐" and ("中E" in note or "强E" in note):
            self.sleep(0.65)
        if ok and who == "零":
            self.task.wait_until(self.is_cycle_full, time_out=1)
        return ok

    def perform(self):
        task = self.task
        session = task.combat_session
        chars = task.chars
        if not session.switch_enabled:
            return super().perform()
        if getattr(task, "_cloud_session", None) is not session or getattr(task, "_cloud_chars", None) is not chars:
            task._cloud_session = session
            task._cloud_chars = chars
            task._cloud_team = identify(chars)
            task._cloud_turn = 0
            if task._cloud_team:
                p = PLANS[task._cloud_team]
                for c, name in zip(chars, p["slots"]):
                    c.axis_name = c.char_name = name
                    c._first_q = False
                task.log_info("战力云 " + task._cloud_team + " 队 " + " / ".join(p["slots"]))
            else:
                task.log_info("战力云未匹配阵容，使用默认战斗 " + str([c.element.name for c in chars]))
        if not task._cloud_team:
            return super().perform()
        p = PLANS[task._cloud_team]
        turns = p["turns"]
        for _ in range(len(turns)):
            who, actions = turns[task._cloud_turn]
            target = chars[p["slots"].index(who)]
            if not target.is_dead:
                break
            task._cloud_turn = (task._cloud_turn + 1) % len(turns)
        else:
            self.continues_normal_attack(0.45)
            return
        self.check_combat()
        if self is not target:
            intro = self.is_cycle_full()
            task._switch_to_char(SwitchDecision(target=target, reason="战力云", priority=1,
                                                has_intro=intro),
                                 current_char=self, log_prefix="战力云切换", time_out=4)
            # 等待自动战斗主循环重新获取当前角色，切人失败不会在错误槽位出招。
            return
        self.last_perform = self.clock.now()
        task.record_first_engage(self)
        if self.has_intro:
            self.add_intro_motion_freeze(self.last_perform)
            self.wait_intro(click=False)
        if not any(a[0] == "ARC" for a in actions):
            self.click_arc()
        used = False
        for op, duration, note in actions:
            self.check_combat()
            if not self.is_current_char or self.is_dead:
                return
            if who == "达芙蒂尔" and op == "A" and "自动释放" in note:
                task.log_info("战力云 达芙蒂尔 幻影移行由游戏自动触发，不额外连点")
                continue
            ok = self._step(op, duration, note)
            used |= bool(ok)
            task.log_info(f"战力云 {who} {op} {'执行' if ok else '未就绪或未确认'}")
        self.has_intro = False
        if not used:
            self.continues_normal_attack(0.55)
        self.wait_switch_cd()
        task.refresh_cd()
        task._cloud_turn = (task._cloud_turn + 1) % len(turns)

