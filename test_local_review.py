import base64
from pathlib import Path
import unittest
from unittest.mock import patch

import ledger
import local_review


class OfflineReviewTests(unittest.TestCase):
    def test_sample_story_keeps_different_kinds_of_evidence(self):
        text = ("今年夏天我准备做 AI 自媒体，一直拖到国庆才开始第一条视频。"
                "总是想得太多，做得太少，但也算利用下班的时间做出了几条视频。明年我希望能坚持下来，每周一条。")
        with patch("socket.socket", side_effect=AssertionError("不应联网")):
            response = local_review.analyze("story", {"year": "2026", "text": text})
        self.assertEqual(response["provider"], "local")
        report = response["result"]
        self.assertEqual(report["title"], "下班后的镜头")
        self.assertIn("做出", report["quote"])
        self.assertIn("拖到", report["insights"][1]["evidence"])
        self.assertIn("每周一条", report["insights"][3]["evidence"])
        self.assertIn("成片", report["action"])
        for quote in [report["quote"], *(i["evidence"] for i in report["insights"])]:
            self.assertIn(quote, text)

    def test_plan_and_negation_are_not_reported_as_achievements(self):
        for text in ("我明年希望学会游泳，每周练两次。", "我没有完成那个项目。",
                     "日记只有一行", "原来打算学会游泳。"):
            with self.subTest(text=text):
                report = local_review.analyze("story", {"text": text})["result"]
                self.assertIn("补一句", report["insights"][0]["body"])
                self.assertIn(report["quote"], text)
        report = local_review.analyze("story", {"text": "今年做完了视频，明年打算多陪伴家人。"})["result"]
        self.assertIn("双方", report["action"])

    def test_bills_come_from_actual_demo_totals_and_no_model(self):
        files = [{"name": p.name, "data": base64.b64encode(p.read_bytes()).decode()}
                 for p in sorted(Path(__file__).with_name("samples").glob("*.csv"))]
        data = ledger.summarize(files)["analysisInput"]
        with patch("socket.socket", side_effect=AssertionError("不应联网")):
            report = local_review.analyze("bills", data)["result"]
        self.assertEqual([i["title"] for i in report["findings"]], ["主要花销", "值得保留", "可以调整", "待核实"])
        self.assertIn("6,830 元", report["summary"])
        self.assertIn("合计", report["findings"][0]["body"])
        self.assertIn("300 元", report["findings"][3]["evidence"])

    def test_no_confirmed_spending_and_missing_categories(self):
        data = {"已确认净支出（元）": 0, "待核笔数": 1, "待核金额（元）": 50,
                "覆盖交易日期": ["2026-10-01", "2026-10-01"], "分类净支出（元）": {},
                "月度净支出（元）": {"2026-10": 0}}
        report = local_review.analyze("bills", data)["result"]
        self.assertIn("没有用途明确", report["findings"][0]["body"])
        data.update({"已确认净支出（元）": 88, "待分类消费笔数": 2,
                     "月度净支出（元）": {"2026-10": 88}, "分类净支出（元）": {"待分类消费": 88}})
        report = local_review.analyze("bills", data)["result"]
        self.assertIn("待分类 2 笔，净额 88 元", report["findings"][-1]["evidence"])
        self.assertIn("待分类", report["action"])
        story = local_review.analyze("story", {"text": "明年希望跑步。", "bills": data})["result"]
        self.assertIn("88 元", story["insights"][-1]["body"])
        self.assertNotIn("88 元", story["insights"][-1]["evidence"])

    def test_invalid_input(self):
        for kind, data in [("bills", {}), ("story", {"text": "。；！"}), ("story", {"text": "字" * 12001}),
                           ("story", {"text": "明年希望跑步。", "bills": []}), ("other", {})]:
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                local_review.analyze(kind, data)

    def test_fully_refunded_in_a_later_month(self):
        data = {"覆盖交易日期": ["2026-01-25", "2026-02-01"], "分类净支出（元）": {"日用购物": 0},
                "月度净支出（元）": {"2026-01": 29.9, "2026-02": -29.9},
                "已确认净支出（元）": 0, "已付消费（元）": 29.9, "已匹配退款（元）": 29.9}
        report = local_review.analyze("bills", data)["result"]
        self.assertIn("已确认净支出 0 元", report["summary"])
        self.assertIn("已扣回退款 29.9 元", report["findings"][3]["evidence"])
        self.assertNotIn("%", report["findings"][0]["body"])


if __name__ == "__main__":
    unittest.main()
