"""Evidence-based annual reviews generated entirely in this process."""

from datetime import date
from decimal import Decimal, InvalidOperation
import re

import ledger


def _fen(value):
    try:
        amount = Decimal(str(value))
        if not amount.is_finite() or abs(amount) > 10**17:
            raise ValueError
        cents = amount * 100
        if cents != cents.to_integral_value():
            raise ValueError
        return int(cents)
    except (ValueError, InvalidOperation):
        raise ValueError("账单金额无效，请从消费账本重新生成。") from None


def _count(value):
    if type(value) is not int or value < 0:
        raise ValueError("账单笔数无效，请从消费账本重新生成。")
    return value


def _period(data):
    period = data.get("覆盖交易日期")
    if not isinstance(period, list) or len(period) != 2:
        raise ValueError("缺少账单的起止日期。")
    try:
        if date.fromisoformat(period[0]) > date.fromisoformat(period[1]):
            raise ValueError
    except (TypeError, ValueError):
        raise ValueError("账单的起止日期无效。") from None
    return period


def _bills(data):
    period = _period(data)
    raw_categories = data.get("分类净支出（元）")
    raw_months = data.get("月度净支出（元）")
    if not isinstance(raw_categories, dict) or not isinstance(raw_months, dict):
        raise ValueError("缺少分类或月度汇总，请先导入账单。")
    categories = {name: _fen(amount) for name, amount in raw_categories.items()}
    months = {month: _fen(amount) for month, amount in raw_months.items()}
    net = _fen(data.get("已确认净支出（元）"))
    if sum(categories.values()) != net or sum(months.values()) != net or any(v < 0 for v in categories.values()):
        raise ValueError("分类和月份合计与净支出不一致，请重新生成汇总。")
    pending = _count(data.get("待核笔数", 0))
    unknown_count = _count(data.get("待分类消费笔数", 0))
    metrics = {"net": net, "pending": _fen(data.get("待核金额（元）", 0)),
               "refund": _fen(data.get("已匹配退款（元）", 0))}
    notes = data.get("核对提示", [])
    if not isinstance(notes, list) or not all(isinstance(note, str) for note in notes):
        raise ValueError("账单的核对提示无效。")
    # Older summary files expose this warning as a note, not a separate counter.
    refund_warnings = sum(int(m.group(1)) for note in notes
                          if (m := re.match(r"([0-9]{1,8}) 笔消费状态提到退款但缺关联退款流水", note)))
    return ledger.spending_report(metrics, categories, months, period, pending, refund_warnings, unknown_count)


# Match individual clauses so that “还没发出第一条，但已经录好了素材” can
# support a difficulty and a completed step without treating them as the same.
FUTURE = re.compile(r"明年|下个?月想|打算|准备(?=[去把将学做参加])|计划(?=[要去把是在每])|希望|目标是|想要|争取")
BLOCK = re.compile(r"拖到|拖延|搁置|停在|停了|卡在|卡住|分心|闲置|没时间|没精力|没能|还没|没坚持|没做|没发|没(?:有)?(?:完成|学会|交付)|一直没|想得太多|做得太少|反复返工|特别累")
RESULT = re.compile(r"做出|做完|完成了?|做成|达成|学会|考过|通过了|交付|交稿|拿到|录好|上线了|发表了|发出|坚持了|终于开始|第一次.{1,10}了|(?:录|剪|发|跑|写|读|做|练)了")
RHYTHM = re.compile(r"每[周天年月晚]|每个周末|下班[后时的]|周末|定期|坚持|固定|习惯")
NEGATED = re.compile(r"没[有能]?.{0,5}$|尚未.{0,3}$|未能.{0,3}$|很难.{0,3}$|不一定.{0,3}$")
TOPICS = (
    (r"视频|自媒体|剪辑|拍摄", "视频", "选一个能录完的小题目，留下一个成片。月底记下实际发布了几条，以及最费时间的一步。"),
    (r"跑步|健身|骑行|游泳|运动", "运动", "下个月给自己留一次适合的运动时间，记下实际做了什么、感受如何，再决定下一次怎么排。"),
    (r"阅读|看书|读书", "阅读", "下次阅读后，用一句话记下能用到的想法；月底看看自己在哪件小事上试过它。"),
    (r"课程|备考|学习|考试", "学习", "从学过的内容中选一个小练习，留下一份可以回看的结果，月底再看还卡在哪里。"),
    (r"家人|父母|孩子|陪伴", "陪伴", "找一个双方都方便的时间一起做件事，月底回看这次安排是否合适。"),
    (r"项目|产品|工作|接单", "工作", "下个月给手头一件事定一个看得见的交付物，完成后记下用了哪几步。"),
)


def _topic(text):
    return next(((name, action) for pattern, name, action in TOPICS if re.search(pattern, text)), ("", ""))


def _story(data):
    source = data.get("text")
    if not isinstance(source, str) or not 0 < len(source.strip()) <= 12000:
        raise ValueError("请输入 1 至 12,000 字的经历。")
    if set(data) - {"year", "text", "bills"}:
        raise ValueError("经历包含未识别的字段，请重新生成。")
    excerpts = []
    hits = {}
    goal_priority = 0
    for sentence in re.split(r"[。！？!?；;\r\n]+", source):
        future_scope = False
        for clause in re.finditer(r"[^，,]+", sentence):
            part = clause.group().strip()
            if not re.search(r"[^\W_]", part):
                continue
            excerpts.append(part[:120])
            prospective = FUTURE.search(part)
            if prospective:
                future_scope = True
                priority = 2 if re.search(r"明年|下个?月", part) else 1
                if priority > goal_priority and not re.search(r"原[来本]|本来|曾经|当时|去年|年初|今年夏天", part):
                    hits["goal"] = sentence[clause.start():clause.start() + 120].strip()
                    goal_priority = priority
            if re.search(r"终于|实际上|后来|已经|但也算|一直拖到", part):
                future_scope = bool(prospective)
            for role, pattern in (("result", RESULT), ("block", BLOCK), ("rhythm", RHYTHM)):
                match = pattern.search(part)
                if not match or role in hits:
                    continue
                if role in ("result", "rhythm") and (future_scope or NEGATED.search(part[:match.start()])):
                    continue
                if role == "block" and future_scope:
                    continue
                start = max(0, match.start() - 25) if len(part) > 120 else 0
                quote = part[start:start + 120]
                hits[role] = quote
    if not excerpts:
        raise ValueError("请至少写下一件做过的事情或一个想尝试的改变。")
    anchor = next((hits[k] for k in ("result", "block", "goal", "rhythm") if k in hits), excerpts[0])
    focus = hits.get("goal") or hits.get("rhythm") or anchor
    subject, next_step = _topic(focus)
    anchor_subject, _ = _topic(anchor)
    if not subject and ("goal" not in hits or re.search(r"坚持下来|接着做|继续下去", focus)):
        _, next_step = _topic(anchor)
    milestone = re.search(r"第[一二三四五六七八九十\d]+(?:条视频|次交付|篇文章|次面试|本书|份订单|场比赛|个订单|份工作|场演出)", anchor)
    if milestone:
        title = milestone.group()
    elif anchor_subject == "视频" and "下班" in anchor and "result" in hits:
        title = "下班后的镜头"
    elif anchor_subject:
        title = f"关于{anchor_subject}的这一页"
    else:
        short = next((p for p in [anchor, *excerpts] if 2 <= len(p) <= 14), "")
        title = short or "写下的这一幕"
    if "result" in hits:
        reason = "这句写到了一个已经做出的动作，可以据此回头找作品、记录或当时留下的结果。"
    elif "block" in hits:
        reason = "你在这句里写下了一个卡点，复盘可以从它发生的那一次开始。"
    elif "goal" in hits:
        reason = "你在这句里提到了一个愿望。回看下一年的时候，可以从愿望有没有迈出第一步说起。"
    else:
        reason = "这句选自你写下的经历。补一句当时具体做了什么，这一幕会更清楚。"
    cards = [
        ("result", "留下了什么", "按这次经历找一份能回看的结果。再想一想，前面哪个动作真正帮到了它？",
         "补一句可以核实的结果，例如那次做完、交出或学会了什么。"),
        ("block", "卡住的那一步", "回到这句话对应的那一次，看看是缺时间、条件，还是做法需要换。先确认原因，再决定要不要减少投入。",
         "原文里还难以判断哪些投入没有回报。可以补一个花了力气、结果却和预期不同的例子。"),
        ("rhythm", "下次还用得上的安排", "这段安排帮你腾出了时间，还是占用了时间？先圈出值得保留的一步，下个月再试一次。",
         "挑前文中自己最满意的一件事，补写当时哪些条件帮了忙，再决定下个月能否复用。"),
        ("goal", "先试一个月", "把这句话当作待试的方向，为第一次动手定个时间。月底只看实际做了什么，再改下一步。",
         "还可以补一句明年最想改变什么。先选一个下个月能看见结果的小动作。"),
    ]
    insights = [{"title": title, "body": found if role in hits else missing, "evidence": hits.get(role, anchor)}
                for role, title, found, missing in cards]
    if "bills" in data:
        bills = data["bills"]
        if not isinstance(bills, dict):
            raise ValueError("请提交已确认的账单汇总。")
        interval = _period(bills)
        net = ledger.money_text(_fen(bills.get("已确认净支出（元）")))
        insights[-1]["body"] += f"同次选入的账单在 {interval[0]} 至 {interval[1]} 确认净支出 {net}，可对照明年的安排另定预算。"
    other = next((hits[k] for k in ("goal", "block", "rhythm") if k in hits and hits[k] != anchor), "")
    tagline = "你还写下了这样一句话——“" + other + "”" if other else "再看一次自己留下的这段经历。"
    return {"title": title, "tagline": tagline, "quote": anchor,
            "reason": reason, "question": "再遇到这件事，你最想保留哪个做法，或先改哪一步？",
            "insights": insights, "action": next_step or "下个月选一次可以实际动手的机会，记下日期和完成的一步，月底回来对照原来的想法。"}


def analyze(kind, payload):
    if kind not in ("story", "bills") or not isinstance(payload, dict):
        raise ValueError("请选择账单或经历，并导入要分析的资料。")
    return {"result": _story(payload) if kind == "story" else _bills(payload),
            "provider": "local", "agent": "映年本机分析", "model": "规则分析", "location": "仅在本机处理"}
