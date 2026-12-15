# -*- coding: utf-8 -*-
"""只读诊断：把领券中心任务列表全量打印出来，并标注本项目脚本会不会做。"""
import os
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

import _boot  # noqa: F401,E402
import _patch_login  # noqa: E402

_patch_login.apply()

import jd_lqzx as L  # noqa: E402
from account_common import run_main  # noqa: E402
from task_common import TYPE_BROWSE, as_int, task_done  # noqa: E402


class Dump(L.CouponClient):
    def run(self):
        try:
            tasks, ext = self.task_list()
            widget_id = str((ext or {}).get("widgetsTaskId") or "")
            print("任务总数: %d   widgetsTaskId=%s" % (len(tasks), widget_id))
            print("-" * 96)
            for i, task in enumerate(tasks, 1):
                name = str(task.get("assignmentName") or task.get("title") or "")
                aid = str(task.get("encryptAssignmentId") or "")
                atype = as_int(task.get("assignmentType"))
                done = task_done(task)
                cnt = as_int(task.get("completionCnt"))
                lim = as_int(task.get("assignmentTimesLimit"))
                can = task.get("canParticipation")
                ts = as_int(task.get("timeStatus"), 1)
                rows = []
                for row in task.get("rewards") or []:
                    if isinstance(row, dict):
                        rows.append("%s|type=%s|x%s" % (
                            row.get("rewardName"), row.get("rewardType"), row.get("quantity")))
                bean = L.bean_task(task)
                is_widget = bool(widget_id) and aid == widget_id
                if not bean:
                    verdict = "跳过：奖励不是京豆"
                elif is_widget or atype == TYPE_BROWSE:
                    verdict = "会做"
                else:
                    verdict = "跳过：类型 %s 不在处理范围" % atype
                print("%2d. [%s] type=%s 完成%s/%s can=%s timeStatus=%s  %s" % (
                    i, "已完成" if done else "未完成", atype, cnt, lim, can, ts, name))
                print("      奖励: %s" % ("; ".join(rows) or "无"))
                print("      判定: %s%s" % (verdict, "（小组件）" if is_widget else ""))
        finally:
            self.close()


def main():
    run_main(lambda cookie: Dump(cookie=cookie).run(),
             errors=(ValueError,), notice="只读诊断：不提交任何任务")


if __name__ == "__main__":
    main()
