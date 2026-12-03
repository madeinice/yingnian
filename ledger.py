"""Local WeChat Pay / Alipay reconciliation. Monetary values use integer fen."""

import base64
import binascii
import csv
import hashlib
import io
import posixpath
import re
import unicodedata
import zipfile
from collections import defaultdict
from datetime import datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import PurePath
from xml.etree import ElementTree as ET


MIB = 1024 ** 2
CATEGORIES = ["住房", "日用购物", "餐饮", "交通", "休闲", "健康", "教育", "通讯",
              "生活服务", "旅行住宿", "运动健身", "宠物", "公益捐赠", "其他消费"]
ALIASES = {
    "date": ("交易时间", "交易创建时间", "交易日期", "付款时间"),
    "amount": ("金额(元)", "金额", "交易金额(元)", "交易金额"),
    "flow": ("收/支", "收入/支出", "收支类型", "收支"),
    "kind": ("交易类型", "交易分类", "类型"),
    "status": ("当前状态", "交易状态", "状态"),
    "id": ("交易单号", "交易订单号", "交易号", "订单号"),
    "merchant_id": ("商户单号", "商家订单号", "商户订单号"),
    "original": ("原交易单号", "原交易订单号", "原交易号", "原订单号"),
    "party": ("交易对方", "交易对手", "对方名称"),
    "item": ("商品", "商品说明", "商品名称", "交易说明"),
    "note": ("备注","交易备注","付款备注","转账备注","收款方备注","付款方备注"),
}
RULES = {
    "餐饮": (
        "餐饮 美食 餐馆 餐厅 饭店 饭馆 食堂 餐费 饭钱 饭费 外卖 午餐 晚餐 早餐 夜宵 聚餐 快餐 "
        "菜钱 菜金 买菜 菜款 蔬菜 果蔬 蔬果 生鲜 水果 鲜果 鲜肉 猪肉 鸡肉 牛肉 羊肉 水产 海鲜 果品 "
        "菜市场 菜园子 农贸市场 菜摊 菜铺 肉铺 粮油 米面 副食品 副食店 食品店 食品商行 食品经营部 食品超市 食品有限公司 "
        "食品饮料 饮品 饮料 矿泉水 纯净水 果汁 奶茶 咖啡 甜品 糕点 蛋糕 面包 烘焙 饼干 牛奶 酸奶 冰淇淋 "
        "零食 零食很忙 良品铺子 三只松鼠 坚果 炒货 板栗 糖炒栗子 薯片 巧克力 辣条 小吃 零嘴 休闲食品 "
        "大米 鸡蛋 豆腐 番茄 西红柿 黄瓜 青菜 白菜 香蕉 草莓 葡萄 荔枝 西瓜 芒果 橙子 红富士 苹果汁 苹果干 鲜奶 "
        "面馆 粉店 米线 米粉店 螺蛳粉 麻辣烫 火锅 烧烤 烤肉 卤味 包子 水饺 汉堡 炸鸡 馄饨 沙县 兰州拉面 "
        "瑞幸 星巴克 蜜雪冰城 霸王茶姬 肯德基 麦当劳 华莱士 海底捞 必胜客 绝味鸭脖 盒马鲜生 叮咚买菜 钱大妈 百果园"
    ),
    "住房": "住房 房租 租金 租房 房贷 物业 水电 水费 电费 燃气费 取暖费 装修 家装 开锁 换锁 锁芯 指纹锁 配钥匙 房屋维修 管道疏通 空调维修 家电维修 家政保洁",
    "交通": "交通 地铁 公交 铁路 高铁 动车 火车票 汽车票 车票 机票 航空客票 停车 车位费 过路费 高速通行费 加油 油站 充电桩 汽车充电 新能源充电 打车 网约车 出租车 滴滴出行 曹操出行 出行车费 顺风车 共享单车 自行车骑行 洗车 汽车维修 汽车保养 汽车开锁 代驾",
    "休闲": "娱乐 影院 电影票 影城 演唱会 音乐节 戏剧 演出 景区门票 游乐园 游艺 电子游戏 游戏充值 游戏点卡 桌游 棋牌 量贩KTV 视频会员 音乐会员 爱奇艺会员 腾讯视频",
    "健康": "医疗 健康体检 体检费 药店 药房 大药房 药品 挂号 门诊 医院 诊所 口腔科 牙科 治疗费 诊疗费 中药 西药 处方药",
    "教育": "教育 培训 学费 补习 课时费 课程费 教材 教辅 书籍 图书 书店 考试报名 报名费 文具 新华书店 网课",
    "通讯": "通讯 通信 话费 宽带 手机套餐 流量包 移动营业厅 电信营业厅 联通营业厅 中国移动 中国电信 中国联通",
    "日用购物": "日用品 家用用品 收纳用品 洗护 纸巾 卫生纸 抽纸 洗衣液 洗发水 牙膏 沐浴露 洗洁精 服饰 服装 鞋服 童装 女装 男装 数码 充电器 手机壳 电池 鼠标 键盘 家用电器 美妆 化妆品 护肤品 灯具 家具 床品 文创礼品 母婴用品 纸尿裤",
    "生活服务": "生活服务 理发 美发 美容 美甲 干洗 洗衣店 修鞋 照相馆 打印费 复印 快递费 快递运费 寄件费 顺丰速运",
    "旅行住宿": "旅行住宿 酒店住宿 住宿费 酒店 民宿 青年旅舍 宾馆 客栈 青旅 旅店",
    "运动健身": "运动健身 健身房 游泳馆 羽毛球馆 瑜伽馆 健身课 体育场馆 球场费",
    "宠物": "宠物 猫粮 狗粮 猫砂 宠粮",
    "公益捐赠": "公益捐赠 公益捐款 慈善捐款 爱心捐赠",
}
# Descriptions such as 电饭煲 or 咖啡机 identify the article, not the food in its name.
PRODUCT_TERMS = {
    "日用购物": "咖啡机 咖啡杯 磨豆机 牛奶杯 果汁杯 榨汁机 豆浆机 破壁机 电饭煲 面包机 烤箱 空气炸锅 烧烤架 火锅锅具 奶茶杯 水果刀 蔬菜种子 水果种子 电水壶 保温杯 坚果手机 苹果手机 苹果手机壳 苹果充电器 小米手机 手机保护壳 水果盘 水果碗 蛋糕模具 餐具 洗菜盆 食品包装袋 食品包装盒 食品保鲜袋 食物保鲜袋 坚果夹 牙膏 沐浴露 洗发水 口红",
    "交通": "医院停车 医院车场 酒店停车 商场停车 停车费 停车缴费 汽车开锁",
    "宠物": "动物医院 宠物医院 宠物药店 宠物药房 宠物食品 宠物零食 猫咪零食 狗狗零食 宠物用品 宠物诊所",
    "健康": "大药房 药房 药店",
    "休闲": "芒果TV会员 芒果TV",
    "餐饮": "医院食堂 学校食堂 医院餐厅 酒店餐厅 酒店自助餐 铁路餐饮 飞机餐 机场餐厅",
    "教育": "餐饮培训 烘焙课程 烘焙培训 健身教练培训",
}
STORE_TERMS = {
    "日用购物": "百货 日用 家居 购物 超市 商超 便利店 小卖部 大卖场 商贸城 沃尔玛 山姆会员店 物美 服装店",
    "交通": "交通出行",
    "休闲": "休闲娱乐 文化休闲",
}
UNCLASSIFIED = "待分类消费"
PENDING = "待确认"
OMIT = "不纳入"


def compile_terms(groups):
    categories = {word.casefold(): category for category, words in groups.items() for word in words.split()}
    pattern = re.compile("|".join(re.escape(w) for w in sorted(categories,key=len,reverse=True)))
    return pattern, categories


PRODUCT_MATCH = compile_terms(PRODUCT_TERMS)
PURPOSE_MATCH = compile_terms(RULES)
STORE_MATCH = compile_terms(STORE_TERMS)
MERCHANT_FORM = re.compile(r"个体工商户|有限公司|(?:店|铺|摊|馆|餐厅|商行|超市|市场|公司|经营部|中心|医院|诊所|药房|食堂|工作室|营业部)(?:\([^()]*\))?$")
TRANSFER_MERCHANT_BRANDS = frozenset("零食很忙 良品铺子 麦当劳 肯德基 蜜雪冰城 星巴克 瑞幸 海底捞 必胜客 叮咚买菜 百果园".split())


def category_match(value, matcher):
    pattern, categories = matcher
    terms = [m.group() for m in pattern.finditer(value.casefold())]
    if not terms:
        return None
    # Mixed items or an ambiguous trading name are weak evidence for a whole payment.
    if len({categories[t] for t in terms}) > 1:
        return None
    term = max(terms, key=len)
    return categories[term], term


def infer_category(row, personal_transfer):
    sources = [("商品说明",row["item"]), ("备注",row["note"]), ("交易分类",row["kind"])]
    nonfood = "非食品" in row["item"]
    party = row["party"]
    if not personal_transfer or MERCHANT_FORM.search(party) or party in TRANSFER_MERCHANT_BRANDS:
        sources.append(("商户",party))
    for matcher in (PURPOSE_MATCH, STORE_MATCH):
        for label, raw in sources:
            # Prefixes like “转账备注” and “二维码收款” describe the payment channel.
            value = re.sub(r"^(?:转账备注|收款方备注|付款方备注)\s*[:：]\s*", "", raw)
            if not value:
                continue
            if personal_transfer and label in ("商品说明","备注") and party and party in value:
                # Some exports put “转账给昵称” in the item column as well as the recipient column.
                if re.sub(r"[向给与付\s:：()\-]|微信|转账|红包|付款|收款|支付|对方|来自", "", value.replace(party,"")) == "":
                    continue
            if label == "备注" and any(w in value for w in ("不清楚", "用途不明", "用途未明", "待核实用途", "未确认是")):
                continue
            match = None
            if matcher is PURPOSE_MATCH:
                match = category_match(value, PRODUCT_MATCH)
                if label == "商品说明" and value == "苹果":
                    match = ("餐饮", value)
            match = match or category_match(value, matcher)
            if match and not (nonfood and match[0] == "餐饮"):
                category, term = match
                return category, f"{label}含「{term}」"
    return None


def normalized(value):
    return unicodedata.normalize("NFKC", str(value)).strip().strip("\ufeff").strip()


def spreadsheet_rows(raw):
    """Read bounded worksheet data and shared strings without running workbook code."""
    def xml(z, path):
        data = z.read(path)
        if b"<!doctype" in data.lower() or b"<!entity" in data.lower():
            raise ValueError("工作簿包含不支持的 XML 声明。")
        return ET.fromstring(data)

    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            if len(z.infolist()) > 4096 or sum(i.file_size for i in z.infolist()) > 64 * MIB:
                raise ValueError("工作簿解压后过大，请按月份分批导出。")
            strings = []
            if "xl/sharedStrings.xml" in z.namelist():
                for entry in xml(z, "xl/sharedStrings.xml").findall("{*}si"):
                    strings.append("".join(t.text or "" for t in entry.iterfind(".//{*}t")))
            rels = xml(z, "xl/_rels/workbook.xml.rels")
            paths = {r.get("Id"): r.get("Target", "") for r in rels if r.get("TargetMode") != "External"}
            workbook = xml(z, "xl/workbook.xml")
            props = workbook.find("{*}workbookPr")
            epoch = datetime(1904, 1, 1) if props is not None and props.get("date1904") in ("1", "true") else datetime(1899, 12, 30)
            for sheet in workbook.findall(".//{*}sheet"):
                key = next((v for k, v in sheet.attrib.items() if k.endswith("}id")), None)
                target = paths.get(key, "").replace("\\", "/")
                path = posixpath.normpath(posixpath.join("xl", target)).lstrip("/")
                if not path.startswith("xl/worksheets/") or path not in z.namelist():
                    continue
                rows = []
                for row in xml(z, path).iterfind(".//{*}sheetData/{*}row"):
                    line = []
                    for cell in row.findall("{*}c"):
                        letters = re.match(r"([A-Z]{1,3})", cell.get("r", ""))
                        idx = 0
                        if letters:
                            for ch in letters[1]:
                                idx = idx * 26 + ord(ch) - 64
                            idx -= 1
                        else:
                            idx = len(line)
                        if idx >= 100:
                            continue
                        line.extend([""] * (idx + 1 - len(line)))
                        v = cell.findtext("{*}v", "")
                        if cell.get("t") == "s":
                            v = strings[int(v)]
                        elif cell.get("t") == "inlineStr":
                            v = "".join(t.text or "" for t in cell.iterfind(".//{*}t"))
                        line[idx] = v
                    rows.append(line)
                    if len(rows) > 100000:
                        raise ValueError("单个工作表超过十万行，请分批导出。")
                yield rows, epoch
    except (zipfile.BadZipFile, KeyError, IndexError, ET.ParseError, RuntimeError, NotImplementedError) as exc:
        raise ValueError("无法读取 XLSX。请先解压下载包，选择未加密的对账工作簿。") from exc


def csv_rows(raw):
    for encoding in ("utf-8-sig", "gb18030", "utf-16"):
        try:
            string = raw.decode(encoding)
        except (UnicodeError, LookupError):
            continue
        if "\x00" not in string:
            break
    else:
        raise ValueError("无法识别账单文本编码，请另存为 UTF-8 CSV。")
    sep = "\t" if any("交易时间\t" in row for row in string.splitlines()[:120]) else ","
    try:
        rows = list(csv.reader(io.StringIO(string, newline=""), delimiter=sep))
    except csv.Error as exc:
        raise ValueError("CSV 格式不完整，请重新选择账单。") from exc
    return [(rows, datetime(1899, 12, 30))]


def date_string(value, epoch):
    v = normalized(value)
    if re.fullmatch(r"\d{5}(\.\d+)?", v):
        return (epoch + timedelta(days=float(v))).isoformat(sep=" ", timespec="seconds")
    v = v.replace("/", "-").replace("年","-").replace("月","-").replace("日","")
    match = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})(?:[ T](\d{1,2}):(\d{2})(?::(\d{2}))?(?:\.\d+)?)?", v)
    if not match:
        raise ValueError("日期格式无法识别")
    return datetime(*(int(x or 0) for x in match.groups())).isoformat(sep=" ", timespec="seconds")


def cents(value):
    v = normalized(value).replace(",","").replace("¥","").replace("元","").strip()
    try:
        n = Decimal(v)
        if not n.is_finite() or abs(n) > 10 ** 13 or n != n.quantize(Decimal("0.01")):
            raise ValueError()
        return int(abs(n) * 100)
    except (ValueError, InvalidOperation, OverflowError) as exc:
        raise ValueError("金额格式无法识别") from exc


def classify(row):
    kind, flow, status = (row[k] for k in ("kind","flow","status"))
    if any(s in status for s in ("失败","关闭","撤销","未支付","待支付","待付款","付款中","已取消","已退还","未收款","待确认收款","待对方收款")):
        return "excluded", OMIT, "未实际支付或未完成"
    # A debit marked 已退款 still describes the purchase. Subtract a separate matched credit.
    if "退款" in kind or ("退款" in status and flow not in ("支出","支")):
        if any(t in status for t in ("处理中","退款中","待退款")):
            return "excluded", OMIT, "退款处理中"
        return "refund", PENDING, "等待匹配原交易"
    if any(t in kind for t in ("还款","提现","充值到","零钱充值","余额充值","理财","余额宝","零钱通","账户互转")) or any(
        t in row["item"] for t in ("转入零钱通","零钱通转入","转出零钱通","零钱通转出","转入余额宝","余额宝转入","余额宝转出","信用卡还款","本人账户互转")
    ):
        return "excluded", OMIT, "还款或账户资金划转"
    if flow not in ("支出","支"):
        return "excluded", OMIT, "收入或不计收支"
    transfer = "转账" in kind or "红包" in kind
    identified = infer_category(row,transfer)
    if identified:
        category, reason = identified
        return "expense", category, reason
    if transfer:
        return "pending", PENDING, "收付款信息未说明这笔转账的用途"
    return "expense", UNCLASSIFIED, "已实际支付，商品、商户和备注暂不足以判断具体用途"


def parse_file(name, data, file_key):
    extension = PurePath(name).suffix.lower()
    if extension not in (".csv", ".xlsx"):
        raise ValueError("请选择解压后的 CSV 或 XLSX 个人对账文件。")
    sheets = spreadsheet_rows(data) if extension == ".xlsx" else csv_rows(data)
    result, tables = [], 0
    for rows, epoch in sheets:
        fields = None
        for line_number, line in enumerate(rows, 1):
            if not line or not any(line):
                continue
            if fields is None:
                headers = [normalized(s).replace(" ","") for s in line]
                fields_try = {k:next((headers.index(a) for a in aliases if a in headers), None) for k, aliases in ALIASES.items()}
                if any(fields_try[k] is None for k in ("date","amount","flow","kind")):
                    continue
                if any(k in headers for k in ("交易订单号","交易分类","商家订单号","收/付款方式")):
                    platform = "支付宝"
                elif any(k in headers for k in ("交易类型","当前状态","商户单号")):
                    platform = "微信支付"
                else:
                    raise ValueError(f"{name} 无法识别支付平台。")
                fields = fields_try
                note_columns = [i for i, name in enumerate(headers) if name in ALIASES["note"]]
                tables += 1
                continue
            row = {k:normalized(line[i]) if i is not None and i < len(line) else "" for k,i in fields.items()}
            if len(note_columns) > 1:
                notes = dict.fromkeys(normalized(line[i]) for i in note_columns if i < len(line))
                row["note"] = "；".join(note for note in notes if note not in ("", "/", "-"))
            if not row["date"] or row["date"] in ALIASES["date"] or not row["amount"]:
                continue
            if row["date"].startswith(("-", "共", "合计", "总计", "统计", "温馨提示", "导出")):
                continue
            try:
                row["date"] = date_string(row["date"], epoch)
                row["amount"] = cents(row["amount"])
            except ValueError as exc:
                raise ValueError(f"{name} 第 {line_number} 行：{exc}。") from exc
            row["platform"] = platform
            row["state"], row["category"], row["reason"] = classify(row)
            identity = row["id"].strip("'") if row["id"] not in ("","/","-") else ""
            token = "refund" if row["state"] == "refund" or "退款" in row["kind"] else "transaction"
            raw_key = "|".join((platform, token, identity or f"{file_key}:{tables}:{line_number}"))
            row["key"] = hashlib.sha256(raw_key.encode("utf8")).hexdigest()[:24]
            result.append(row)
    if not tables:
        raise ValueError(f"{name} 找不到个人账单表头，请选择「用于个人对账」导出的原文件。")
    return result


def reconcile(rows, overrides):
    choices = set(CATEGORIES + [OMIT, PENDING])
    originals = defaultdict(list)
    for row in rows:
        if row["state"] in ("expense","pending"):
            chosen = overrides.get(row["key"])
            if chosen is not None:
                if chosen not in choices:
                    raise ValueError("账单分类无效。")
                row.update(category=chosen, state="excluded" if chosen==OMIT else "pending" if chosen==PENDING else "expense", reason="本人核对")
            for ref in set([row["id"],row["merchant_id"]]) - {"","/","-"}:
                originals[(row["platform"],ref)].append(row)
    refunded = defaultdict(int)
    for row in rows:
        if row["state"] != "refund":
            continue
        manual = overrides.get(row["key"])
        if manual == OMIT:
            row.update(state="excluded",category=OMIT,reason="本人核对并排除")
            continue
        keys = [row["original"],row["merchant_id"],row["id"]]
        match = re.search(r"原(?:交易|订单|单)(?:号)?[\s：:]*([A-Za-z0-9_-]+)",row["note"])
        if match:
            keys.insert(0, match[1])
        candidates = {x["key"]:x for k in keys if k not in ("","/","-") for x in originals.get((row["platform"],k),[])}
        if isinstance(manual,str) and manual.startswith("refund:"):
            linked = manual.partition(":")[2]
            candidates = {x["key"]:x for x in rows if x["key"]==linked and x["state"]=="expense" and x["platform"]==row["platform"]}
        if len(candidates) == 1:
            original = next(iter(candidates.values()))
            if original["state"] == "expense" and original["date"]<=row["date"] and refunded[original["key"]] + row["amount"] <= original["amount"]:
                refunded[original["key"]] += row["amount"]
                row.update(category=original["category"], originalKey=original["key"], reason="已匹配原交易")
                continue
        row.update(state="refundPending",category=PENDING,reason="退款原单未核实")


def money_text(fen):
    amount = f"{Decimal(fen) / 100:,.2f}".rstrip("0").rstrip(".")
    return amount + " 元"


def spending_report(metrics, category, months, period, pending_count, refund_review_count, unknown_count=0):
    """Explain confirmed totals without inferring a person's budget or purchase intentions."""
    net = metrics["net"]
    ranked = sorted(((name, cost) for name, cost in category.items() if cost > 0 and name not in (UNCLASSIFIED, "其他消费")),
                    key=lambda item: (-item[1], item[0]))

    def evidence(items):
        return "；".join(f"{name} {money_text(value)}（{value / net:.1%}）" for name, value in items)

    top = ranked[:3]
    summary = f"{period[0]} 至 {period[1]}，已确认净支出 {money_text(net)}。"
    if top:
        summary += f"已识别用途中，花得最多的是{top[0][0]}，占净支出的 {top[0][1] / net:.1%}。"
    if category.get(UNCLASSIFIED,0)>0:
        summary += f"其中尚待分类的已付款净额为 {money_text(category[UNCLASSIFIED])}。"
    major_body = "先从排名靠前的分类查明细，看看大额项目对应哪件事。" if ranked else "现有记录里还没有用途明确且净额为正的消费，请先核对分类和退款。"
    if len(top) >= 2:
        first, second = top[:2]
        together = first[1] + second[1]
        major_body = f"「{first[0]}」和「{second[0]}」合计 {money_text(together)}，占本次已确认净支出的 {together/net:.1%}。" + major_body
    if len(months) > 1 and min(months.values()) != max(months.values()):
        peak = max(months, key=months.get)
        low = min(months, key=months.get)
        major_body += f"有记录的月份中，{peak} 比 {low} 多 {money_text(months[peak] - months[low])}。"
    basics = [r for r in ranked if r[0] in {"住房", "健康", "交通", "通讯", "餐饮"}]
    if basics:
        check = {"住房":"房租和日常水电","健康":"日常诊疗和用药","交通":"工作和生活所需的通勤",
                 "通讯":"经常用到的基础通信服务","餐饮":"平日用餐"}
        main_category = basics[0][0]
        keep_body = f"回看「{main_category}」的明细。若其中主要是{check[main_category]}，下月先给这些必要开支留出预算。"
    else:
        keep_body = "从消费明细里找出高频使用或解决了实际问题的项目，下个月先保留这些用途。现有分类不足以直接判断必要性。"
    choices = [r for r in ranked if r[0] in {"日用购物", "休闲", "教育"}]
    if choices:
        focus = choices[0][0]
        adjust_body = f"先回看「{focus}」里金额靠前的几笔，问自己是否用上了、有没有重复购买。若确有闲置或重复，下一次先暂缓同类购买。"
    else:
        adjust_body = "暂时没有明确的可缩减项目。可在自己的明细里找重复付费或很少使用的服务，确认后再调整。"
    verification = f"待核款项 {pending_count} 笔，共 {money_text(metrics['pending'])}；已扣回退款 {money_text(metrics['refund'])}。"
    verify_body = "打开「待确认」，核实用途或退款原单，再更新报告。" if pending_count or refund_review_count else "当前没有单列的待核款项。可以核对导出日期是否连续，以及其他付款渠道是否另有消费。"
    if refund_review_count:
        verification += f"另有 {refund_review_count} 笔付款提示退款但缺少关联退款流水。"
    action = ("先核对待查款项，再重看受影响的分类。" if pending_count or refund_review_count else "")
    action += f"挑「{choices[0][0]}」中金额靠前的消费复查实际用途，下个月用同一分类再比较。" if choices else "选一笔想调整的支出记下原因，月底回看一次。"
    unknown = category.get(UNCLASSIFIED, 0)
    if unknown_count or unknown:
        verification += f" 已付款待分类 {unknown_count} 笔，净额 {money_text(unknown)}。"
        verify_body = "在「待分类消费」中核对商品或商户，这些钱已计入净支出。"
        if pending_count or refund_review_count:
            verify_body += "另打开「待确认」核实转账用途或退款原单。"
        action = "先核对金额最大的一笔待分类消费，再看主要花销的排名有没有变化。"
    elif ranked and not pending_count and not refund_review_count:
        action = f"在「{ranked[0][0]}」里找出金额最大的一笔，写下这笔钱解决了什么问题。下个月再次遇到同类支出时，对照一次。"
    return {"summary": summary, "findings": [
        {"title":"主要花销","body":major_body,"evidence":evidence(top) or f"已确认净支出 {money_text(net)}。"},
        {"title":"值得保留","body":keep_body,"evidence":evidence(basics[:2]) or "需要结合本人对具体用途的确认。"},
        {"title":"可以调整","body":adjust_body,"evidence":evidence(choices[:2]) or "本次账单没有识别出明确的可选消费分类。"},
        {"title":"待核实","body":verify_body,"evidence":verification},
    ], "action":action}


def summarize(files, overrides=None):
    if not isinstance(files,list) or not 1 <= len(files) <= 24:
        raise ValueError("请选择 1 至 24 份账单。")
    if overrides is None:
        overrides = {}
    if not isinstance(overrides,dict) or not all(isinstance(v,str) for v in overrides.values()):
        raise ValueError("请重新选择账单分类。")
    unique, duplicates, total_bytes = {}, 0, 0
    for f in files:
        if not isinstance(f,dict) or not isinstance(f.get("name"),str) or not isinstance(f.get("data"),str):
            raise ValueError("缺少账单文件内容。")
        if len(f["data"]) > 16*MIB:
            raise ValueError("单份账单上限 12 MB。")
        try:
            raw = base64.b64decode(f["data"], validate=True)
        except (binascii.Error,ValueError) as exc:
            raise ValueError("账单文件解码失败。") from exc
        total_bytes += len(raw)
        if total_bytes>24*MIB:
            raise ValueError("本次导入合计上限 24 MB。")
        for row in parse_file(f["name"], raw, hashlib.sha256(raw).hexdigest()):
            prior = unique.get(row["key"])
            if prior is None:
                unique[row["key"]] = row
            else:
                if prior["amount"] != row["amount"] or prior["date"][:10] != row["date"][:10]:
                    raise ValueError(f'{f["name"]} 中相同交易号的金额或日期冲突，请核对重叠账单。')
                duplicates += 1
                if prior["state"]=="excluded" and row["state"]=="expense":
                    unique[row["key"]] = row
    rows = sorted(unique.values(), key=lambda r:r["date"])
    if not rows:
        raise ValueError("所选账单没有可读取的交易。")
    reconcile(rows, overrides)
    category, months, totals, counts = defaultdict(int), defaultdict(int), defaultdict(int), defaultdict(int)
    for row in rows:
        state, money, month = row["state"], row["amount"], row["date"][:7]
        months[month] += 0
        counts[state] += 1
        totals[state] += money
        if state in ("expense","refund"):
            delta = money if state=="expense" else -money
            category[row["category"]] += delta
            months[month] += delta
    metrics = dict(gross=totals["expense"],refund=totals["refund"],net=totals["expense"]-totals["refund"],pending=totals["pending"]+totals["refundPending"])
    cats = [{"name":k,"cents":v} for k,v in sorted(category.items(),key=lambda pair:-pair[1])]
    monthly = [{"name":k,"cents":v} for k,v in sorted(months.items())]
    period = [rows[0]["date"][:10],rows[-1]["date"][:10]]
    notes = []
    if any(r["id"] in ("","/","-") for r in rows):
        notes.append("部分行没有交易号，不同文件中的这类交易无法可靠去重，请核对重叠导出区间。")
    linked_keys = {r.get("originalKey") for r in rows if r["state"]=="refund"}
    for row in rows:
        row["refundNeedsReview"] = row["state"]=="expense" and "退款" in row["status"] and row["key"] not in linked_keys
    unverified = sum(r["refundNeedsReview"] for r in rows)
    if unverified:
        notes.append(f"{unverified} 笔消费状态提到退款但缺关联退款流水。当前按原付款金额汇总，请补入退款流水后复核。")
    for row in rows:
        row["needsCategoryReview"] = row["state"] == "expense" and row["category"] == UNCLASSIFIED
    counts["unclassified"] = sum(r["needsCategoryReview"] for r in rows)
    metrics["unclassifiedNet"] = category.get(UNCLASSIFIED, 0)
    if counts["unclassified"]:
        notes.append(f"有 {counts['unclassified']} 笔已付款的用途待分类，已计入净支出；可在核对明细中补充具体分类。")
    public_rows = [{k:r[k] for k in ("key","date","platform","kind","status","state","category","amount","party","item","reason","refundNeedsReview","needsCategoryReview")} for r in rows]
    summary = {"覆盖交易日期":period,"支付渠道":sorted({r["platform"] for r in rows}),"已确认净支出（元）":metrics["net"]/100,"已付消费（元）":metrics["gross"]/100,
               "已匹配退款（元）":metrics["refund"]/100,"待核金额（元）":metrics["pending"]/100,"待核笔数":counts["pending"]+counts["refundPending"],
               "待分类净支出（元）":metrics["unclassifiedNet"]/100,"待分类消费笔数":counts["unclassified"],
               "分类净支出（元）":{r["name"]:r["cents"]/100 for r in cats},"月度净支出（元）":{r["name"]:r["cents"]/100 for r in monthly},
               "口径":"仅含导入文件，退款按到账月扣回原分类。缺交易月份不代表零支出。", "核对提示":notes}
    summary["分类占已确认净支出的百分比"] = {
        name:round(value*100/metrics["net"],1) for name,value in category.items()
    } if metrics["net"]>0 else {}
    basic_report = spending_report(metrics, category, months, period, summary["待核笔数"], unverified, counts["unclassified"])
    return dict(period=period,categories=cats,months=monthly,metrics=metrics,counts=dict(counts),duplicates=duplicates,
                rows=public_rows,choices=CATEGORIES,notes=notes,analysisInput=summary,localReport=basic_report)
