"""Regression coverage for automatically classifying personal-payment exports."""
import base64
import csv
import io
from pathlib import Path
import unittest

import ledger


def export_file(rows, platform="wechat"):
    if platform == "wechat":
        fields = ["交易时间", "交易类型", "交易对方", "商品", "收/支", "金额(元)", "当前状态", "交易单号", "备注", "原交易单号"]
    else:
        fields = ["交易时间", "交易分类", "交易对方", "商品说明", "收/支", "金额(元)", "交易状态", "交易订单号", "备注", "原交易单号"]
    data = io.StringIO(newline="")
    w = csv.writer(data)
    w.writerow(fields)
    w.writerows(rows)
    return {"name":platform+".csv", "data":base64.b64encode(data.getvalue().encode("utf-8-sig")).decode()}


def payment(party, item, amount, *, kind="商户消费", flow="支出", status="支付成功",
            order="", note="", original="", date="2026-10-01 10:00:00"):
    return [date, kind, party, item, flow, amount, status, order, note, original]


class LedgerCategoriesTest(unittest.TestCase):
    def test_recognizable_merchants_without_order_ids(self):
        file = export_file([
            payment("零食很忙", "示例食品店（个体工商户）", "19.60"),
            payment("甲师傅开锁 安装指纹锁", "收款方备注:二维码收款", "100"),
            payment("例子超市", "收款方备注:二维码收款", "5"),
            payment("糖炒板栗", "/", "4"),
            payment("示例蔬菜", "收款方备注:二维码收款", "18"),
            payment("示例联系人", "转账备注:微信转账", "100", kind="转账"),
            payment("示例联系人", "转账备注:微信转账", "6000", kind="转账", flow="收入", status="已收款"),
            payment("零钱通", "来自零钱", "6118.34", kind="转入零钱通", flow="中性交易"),
        ])
        report = ledger.summarize([file])
        self.assertEqual([(r["state"],r["category"]) for r in report["rows"]], [
            ("expense","餐饮"),("expense","住房"),("expense","日用购物"),
            ("expense","餐饮"),("expense","餐饮"),("pending","待确认"),
            ("excluded","不纳入"),("excluded","不纳入"),
        ])
        self.assertEqual(report["metrics"]["net"],14660)
        self.assertEqual(report["metrics"]["pending"],10000)
        self.assertEqual(report["analysisInput"]["分类净支出（元）"]["餐饮"],41.6)

    def test_same_price_and_time_without_ids_are_not_duplicates(self):
        row = payment("糖炒板栗","二维码收款",4)
        file = export_file([row, row])
        report = ledger.summarize([file,file])
        self.assertEqual(len({r["key"] for r in report["rows"]}),2)
        self.assertEqual(report["metrics"]["net"],800)
        self.assertEqual(report["analysisInput"]["分类净支出（元）"],{"餐饮":8})

    def test_item_beats_merchant_and_platform_industry(self):
        file = export_file([
            payment("示例超市", "新鲜蔬菜", "22.35", kind="日用百货"),
            payment("示例超市", "日用纸巾", "15.90", kind="日用百货"),
            payment("示例商城", "苹果手机充电器", "79", kind="数码电器"),
            payment("示例宠物用品店", "宠物食品 猫粮", "125", kind="日用百货"),
        ], "alipay")
        report = ledger.summarize([file])
        rows = report["rows"]
        self.assertEqual(rows[0]["category"],"餐饮")
        self.assertEqual(rows[1]["category"],"日用购物")
        self.assertNotEqual(rows[2]["category"],"餐饮")
        self.assertNotEqual(rows[3]["category"],"餐饮")
        self.assertEqual(report["metrics"]["net"],24225)

    def test_personal_transfer_depends_on_purpose(self):
        file = export_file([
            payment("某位亲友", "转账备注:微信转账", "500", kind="转账", note="本月房租"),
            payment("某位亲友", "转账备注:微信转账", "18", kind="转账", note="一起午餐分摊"),
            payment("小板栗", "转账备注:微信转账", "20", kind="转账"),
            payment("某位亲友", "本月房租", "100", kind="转账", flow="收入"),
            payment("示例零食店", "零食", "10", status="支付失败"),
        ])
        report = ledger.summarize([file])
        self.assertEqual([(r["state"],r["category"]) for r in report["rows"]],[
            ("expense","住房"),("expense","餐饮"),("pending","待确认"),
            ("excluded","不纳入"),("excluded","不纳入"),
        ])
        self.assertEqual(report["metrics"]["net"],51800)
        self.assertEqual(report["metrics"]["pending"],2000)

    def test_refunds_and_manual_overrides(self):
        file = export_file([
            payment("某坚果店","糖炒板栗","30",order="order-a"),
            payment("某坚果店","部分退款","10",kind="退款",flow="收入",
                    status="退款成功",original="order-a",order="refund-a",date="2026-10-02 09:00:00"),
        ])
        alipay = export_file([payment("某水果店","新鲜水果","12",order="order-a")],"alipay")
        report = ledger.summarize([file,alipay])
        self.assertEqual(report["metrics"]["net"],3200)
        self.assertEqual(report["analysisInput"]["分类净支出（元）"],{"餐饮":32})
        wx = next(r for r in report["rows"] if r["platform"]=="微信支付" and r["state"]=="expense")
        adjusted = ledger.summarize([file,alipay],{wx["key"]:"日用购物"})
        self.assertEqual(adjusted["metrics"],report["metrics"])
        self.assertEqual(adjusted["analysisInput"]["分类净支出（元）"],{"日用购物":20,"餐饮":12})
        refund = next(r for r in adjusted["rows"] if r["state"]=="refund")
        self.assertEqual(refund["category"],"日用购物")

    def test_unexplained_paid_merchant_remains_in_net(self):
        report=ledger.summarize([export_file([payment("示例甲","商家收款",88)])])
        row=report["rows"][0]
        self.assertEqual(row["state"],"expense")
        self.assertTrue(row["needsCategoryReview"])
        self.assertEqual(report["metrics"]["net"],8800)
        self.assertEqual(report["metrics"]["unclassifiedNet"],8800)
        self.assertEqual(sum(c["cents"] for c in report["categories"]),8800)
        adjusted=ledger.summarize([export_file([payment("示例甲","商家收款",88)])],{row["key"]:"其他消费"})
        self.assertFalse(adjusted["rows"][0]["needsCategoryReview"])
        self.assertEqual(adjusted["metrics"]["net"],8800)
        self.assertEqual(adjusted["metrics"]["unclassifiedNet"],0)

    def test_published_demo_and_agent_privacy(self):
        files=[{"name":p.name,"data":base64.b64encode(p.read_bytes()).decode()}
               for p in sorted(Path(__file__).with_name("samples").glob("*.csv"))]
        report=ledger.summarize(files)
        self.assertEqual(len(report["rows"]),18)
        for key,value in {"gross":705000,"refund":22000,"net":683000,"pending":30000,"unclassifiedNet":0}.items():
            self.assertEqual(report["metrics"][key],value)
        self.assertEqual(report["analysisInput"]["分类净支出（元）"],{
            "住房":4800, "日用购物":1140, "餐饮":530, "交通":240, "休闲":120,
        })
        self.assertNotIn("模拟出租方",str(report["analysisInput"]))
        self.assertNotIn("MOCK-",str(report["analysisInput"]))


if __name__=="__main__":
    unittest.main()
