"""实操工具领用判定测试：保养回执 → 可用单 → 培训方案领用的完整领域规则。

覆盖业务题面的全部约束：
- 待复检工具开不出可用单、办不成新领用；
- 领用必须凭覆盖时段的有效可用单；
- 重叠时段（含未取走的预约）不得签发第二张领用单；
- 归还只解除时段占用，不清除复检标记；
- 复检结论控制标记解除；
- 两门课抢同一工具时，拿不到的课程可按替换规则改办备用工具。
"""
from __future__ import annotations

import pytest

from app.services import tool_loan
from app.store import store

MON = "2026-11-30"
TUE = "2026-12-01"
WED_START = "2026-12-02 09:00"
WED_END = "2026-12-02 11:00"
AFTERNOON_START = "2026-12-02 14:00"
AFTERNOON_END = "2026-12-02 16:00"

TOOL_ID = 4          # 雕刻工具 2 号
BACKUP_ID = 5        # 雕刻工具 2 号（备用）
COURSE_A = 4         # 木雕雕刻实操（周三班）
COURSE_B = 5         # 根雕入门实操（周三班）


@pytest.fixture(autouse=True)
def reset_loan_tables():
    """每个用例前把三张领用表恢复为种子状态，避免用例间相互污染。"""
    from app import seed
    for name in ("tool_maintenance", "tool_availability", "tool_requisition"):
        table = store.rows(name)
        table.clear()
        table.extend(dict(row) for row in seed.SEED_ROWS[name])
    # 工具复检标记复位
    for tool_id in (TOOL_ID, BACKUP_ID):
        tool = store.find("tooling", tool_id)
        tool["待复检"] = False
        tool["复检安排"] = ""
        tool["使用状态"] = "在库"
    yield


class TestMaintenanceRecheck:
    """保养端：试用结果登记与复检标记。"""

    def test_trial_fail_registers_recheck_flag(self):
        result = tool_loan.register_maintenance(
            TOOL_ID, trial_result="不通过", recheck_date=TUE,
            receipt_no="MAINT-MON-01", note="周一试用发现刃口松动",
        )
        assert result["ok"] is True
        tool = store.find("tooling", TOOL_ID)
        assert tool["待复检"] is True
        assert tool["复检安排"] == TUE
        receipt = result["entry"]
        assert receipt["状态"] == "待复检"

    def test_trial_pass_clears_existing_flag(self):
        tool_loan.register_maintenance(TOOL_ID, trial_result="不通过", recheck_date=TUE)
        result = tool_loan.register_maintenance(TOOL_ID, trial_result="通过")
        assert result["ok"] is True
        assert store.find("tooling", TOOL_ID)["待复检"] is False

    def test_recheck_pass_releases_flag(self):
        reg = tool_loan.register_maintenance(
            TOOL_ID, trial_result="不通过", recheck_date=TUE,
        )
        result = tool_loan.resolve_recheck(reg["entry"]["id"], passed=True)
        assert result["ok"] is True
        assert store.find("tooling", TOOL_ID)["待复检"] is False

    def test_recheck_fail_keeps_flag(self):
        reg = tool_loan.register_maintenance(
            TOOL_ID, trial_result="不通过", recheck_date=TUE,
        )
        result = tool_loan.resolve_recheck(reg["entry"]["id"], passed=False)
        assert result["ok"] is True
        assert store.find("tooling", TOOL_ID)["待复检"] is True

    def test_register_maintenance_unknown_tool(self):
        result = tool_loan.register_maintenance(999, trial_result="通过")
        assert result["ok"] is False


class TestAvailabilityGate:
    """实操器材可用单：复检工具被拦、正常工具可开。"""

    def test_recheck_tool_cannot_get_availability(self):
        tool_loan.register_maintenance(
            TOOL_ID, trial_result="不通过", recheck_date=TUE,
        )
        result = tool_loan.issue_availability(
            TOOL_ID, valid_from="2026-12-01 00:00", valid_to="2026-12-31 23:59",
        )
        assert result["ok"] is False
        assert "待复检" in result["message"]

    def test_healthy_tool_availability_issued_and_old_voided(self):
        first = tool_loan.issue_availability(
            TOOL_ID, valid_from="2026-12-01 00:00", valid_to="2026-12-31 23:59",
        )
        second = tool_loan.issue_availability(
            TOOL_ID, valid_from="2026-12-03 00:00", valid_to="2026-12-31 23:59",
        )
        assert first["ok"] and second["ok"]
        old = store.find("tool_availability", first["entry"]["id"])
        assert old["状态"] == "已作废"
        assert second["entry"]["状态"] == "有效"

    def test_invalid_period_rejected(self):
        result = tool_loan.issue_availability(
            TOOL_ID, valid_from="2026-12-31 23:59", valid_to="2026-12-01 00:00",
        )
        assert result["ok"] is False


class TestRequisitionDecision:
    """培训方案端领用判定。"""

    def test_seed_wednesday_requisition_is_pending_todo(self):
        todos = tool_loan.pending_requisitions(COURSE_A)
        assert len(todos) == 1
        assert todos[0]["单号"] == "REQU-0001"
        assert todos[0]["状态"] == "待办"

    def test_recheck_blocks_new_requisition(self):
        tool_loan.register_maintenance(
            TOOL_ID, trial_result="不通过", recheck_date=TUE,
        )
        result = tool_loan.apply_requisition(
            TOOL_ID, COURSE_B, start=AFTERNOON_START, end=AFTERNOON_END,
        )
        assert result["ok"] is False
        assert "待复检" in result["message"]

    def test_requisition_requires_valid_availability(self):
        # 备用工具的可用单只覆盖到 12-31，请求更晚时段应被拒
        result = tool_loan.apply_requisition(
            BACKUP_ID, COURSE_B,
            start="2027-01-05 09:00", end="2027-01-05 11:00",
        )
        assert result["ok"] is False
        assert "可用单" in result["message"]

    def test_overlapping_reservation_blocks_second_requisition(self):
        # 种子 REQU-0001 已占用雕刻工具 2 号周三 09:00~11:00（待办、未取走）
        result = tool_loan.apply_requisition(
            TOOL_ID, COURSE_B, start=WED_START, end=WED_END,
        )
        assert result["ok"] is False
        assert "时段重叠" in result["message"]
        assert "REQU-0001" in result["message"]

    def test_non_overlapping_period_allowed(self):
        result = tool_loan.apply_requisition(
            TOOL_ID, COURSE_B, start=AFTERNOON_START, end=AFTERNOON_END,
        )
        assert result["ok"] is True
        assert result["entry"]["状态"] == "待办"

    def test_unknown_course_or_tool_rejected(self):
        assert tool_loan.apply_requisition(
            TOOL_ID, 999, start=AFTERNOON_START, end=AFTERNOON_END,
        )["ok"] is False
        assert tool_loan.apply_requisition(
            999, COURSE_B, start=AFTERNOON_START, end=AFTERNOON_END,
        )["ok"] is False

    def test_end_before_start_rejected(self):
        result = tool_loan.apply_requisition(
            BACKUP_ID, COURSE_B, start=WED_END, end=WED_START,
        )
        assert result["ok"] is False


class TestCheckoutReturnAndFlag:
    """领出/归还与复检标记的独立性。"""

    def test_checkout_then_return_releases_occupancy_but_keeps_flag(self):
        # 备用工具走一张全新领用单完成领出→归还
        req = tool_loan.apply_requisition(
            BACKUP_ID, COURSE_B, start=AFTERNOON_START, end=AFTERNOON_END,
        )
        req_id = req["entry"]["id"]
        out = tool_loan.checkout_requisition(req_id)
        assert out["ok"] is True
        assert out["entry"]["状态"] == "已领出"
        assert store.find("tooling", BACKUP_ID)["使用状态"] == "已领出"

        # 领出期间给工具挂复检标记（模拟保养端发现问题）
        tool_loan.register_maintenance(
            BACKUP_ID, trial_result="不通过", recheck_date=TUE,
        )
        back = tool_loan.return_requisition(req_id)
        assert back["ok"] is True
        assert back["entry"]["状态"] == "已归还"
        # 关键规则：归还解除占用，但复检标记必须保留
        assert store.find("tooling", BACKUP_ID)["待复检"] is True
        assert store.find("tooling", BACKUP_ID)["使用状态"] == "待复检"
        # 占用已释放：同张单不再出现在占用清单
        assert tool_loan.tool_occupancy(BACKUP_ID) == []

    def test_return_requires_checked_out(self):
        # 种子 REQU-0001 仍是待办，不能直接归还
        result = tool_loan.return_requisition(1)
        assert result["ok"] is False

    def test_checkout_blocked_when_flag_raised_after_issuance(self):
        req = tool_loan.apply_requisition(
            BACKUP_ID, COURSE_A, start=AFTERNOON_START, end=AFTERNOON_END,
        )
        tool_loan.register_maintenance(
            BACKUP_ID, trial_result="不通过", recheck_date=TUE,
        )
        result = tool_loan.checkout_requisition(req["entry"]["id"])
        assert result["ok"] is False
        assert "复检" in result["message"]

    def test_actual_loan_blocks_overlap_until_returned(self):
        req = tool_loan.apply_requisition(
            BACKUP_ID, COURSE_A, start=AFTERNOON_START, end=AFTERNOON_END,
        )
        tool_loan.checkout_requisition(req["entry"]["id"])
        blocked = tool_loan.apply_requisition(
            BACKUP_ID, COURSE_B, start=AFTERNOON_START, end=AFTERNOON_END,
        )
        assert blocked["ok"] is False
        # 归还后时段释放，可再签新单
        tool_loan.return_requisition(req["entry"]["id"])
        again = tool_loan.apply_requisition(
            BACKUP_ID, COURSE_B, start=AFTERNOON_START, end=AFTERNOON_END,
        )
        assert again["ok"] is True


class TestBackupReplacement:
    """替换规则：拿不到工具的课程改办备用工具。"""

    def test_replace_pending_requisition_with_backup(self):
        result = tool_loan.replace_with_backup(1)  # 种子周三预约
        assert result["ok"] is True
        original = store.find("tool_requisition", 1)
        assert original["状态"] == "已替换"
        replacement = result["entry"]
        assert replacement["工具ID"] == BACKUP_ID
        assert replacement["备用替换"] is True
        assert replacement["原领用单ID"] == 1
        assert replacement["状态"] == "待办"
        # 新课的待办应只剩备用单
        todos = tool_loan.pending_requisitions(COURSE_A)
        assert [r["id"] for r in todos] == [replacement["id"]]

    def test_two_courses_contest_same_tool_loser_uses_backup(self):
        # 课程 B 与课程 A 同时段抢同一工具 → 被拒
        contest = tool_loan.apply_requisition(
            TOOL_ID, COURSE_B, start=WED_START, end=WED_END,
        )
        assert contest["ok"] is False
        # 课程 B 改办备用工具成功
        backup_req = tool_loan.apply_requisition(
            BACKUP_ID, COURSE_B, start=WED_START, end=WED_END,
        )
        assert backup_req["ok"] is True
        assert backup_req["entry"]["工具ID"] == BACKUP_ID

    def test_cannot_replace_settled_requisition(self):
        req = tool_loan.apply_requisition(
            BACKUP_ID, COURSE_B, start=AFTERNOON_START, end=AFTERNOON_END,
        )
        rid = req["entry"]["id"]
        tool_loan.checkout_requisition(rid)
        tool_loan.return_requisition(rid)
        result = tool_loan.replace_with_backup(rid)
        assert result["ok"] is False


class TestCancel:
    def test_cancel_pending_releases_period(self):
        result = tool_loan.cancel_requisition(1)
        assert result["ok"] is True
        assert result["entry"]["状态"] == "已撤消"
        # 时段释放后，课程 B 同场申请可以签发
        again = tool_loan.apply_requisition(
            TOOL_ID, COURSE_B, start=WED_START, end=WED_END,
        )
        assert again["ok"] is True

    def test_cancel_checked_out_not_allowed(self):
        req = tool_loan.apply_requisition(
            BACKUP_ID, COURSE_B, start=AFTERNOON_START, end=AFTERNOON_END,
        )
        rid = req["entry"]["id"]
        tool_loan.checkout_requisition(rid)
        assert tool_loan.cancel_requisition(rid)["ok"] is False


class TestEndToEndScenario:
    """题面完整走查：周一试用→周二复检登记→周三待办冲突→替换→归还核对。"""

    def test_full_narrative(self):
        # 1. 保养员按周一试用结果登记周二复检
        reg = tool_loan.register_maintenance(
            TOOL_ID, trial_result="不通过", recheck_date=TUE,
            receipt_no="MAINT-MON-01",
        )
        assert reg["ok"] is True
        # 待复检工具不能办新领用，也开不出新可用单
        assert tool_loan.issue_availability(
            TOOL_ID, valid_from=WED_START, valid_to=WED_END,
        )["ok"] is False
        blocked = tool_loan.apply_requisition(
            TOOL_ID, COURSE_B, start=AFTERNOON_START, end=AFTERNOON_END,
        )
        assert blocked["ok"] is False

        # 2. 培训方案打开周三领用待办，种子预约仍在，且与复检冲突
        todos = tool_loan.pending_requisitions(COURSE_A)
        assert len(todos) == 1 and todos[0]["状态"] == "待办"

        # 3. 课程按替换规则改办备用工具
        replaced = tool_loan.replace_with_backup(todos[0]["id"])
        assert replaced["ok"] is True
        backup_req = replaced["entry"]

        # 4. 备用工具实际领出并归还
        assert tool_loan.checkout_requisition(backup_req["id"])["ok"] is True
        back = tool_loan.return_requisition(backup_req["id"])
        assert back["ok"] is True
        # 原工具复检标记不受备用单归还影响
        assert store.find("tooling", TOOL_ID)["待复检"] is True

        # 5. 周二复检通过后，原工具解除标记、可重新开可用单并承接领用
        resolved = tool_loan.resolve_recheck(reg["entry"]["id"], passed=True)
        assert resolved["ok"] is True
        assert store.find("tooling", TOOL_ID)["待复检"] is False
        new_sheet = tool_loan.issue_availability(
            TOOL_ID, valid_from="2026-12-03 00:00", valid_to="2026-12-31 23:59",
        )
        assert new_sheet["ok"] is True
        new_req = tool_loan.apply_requisition(
            TOOL_ID, COURSE_B,
            start="2026-12-03 09:00", end="2026-12-03 11:00",
        )
        assert new_req["ok"] is True
