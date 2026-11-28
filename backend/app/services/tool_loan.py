"""实操工具领用判定领域服务。

围绕“工具器械 → 保养回执 → 实操器材可用单 → 培训方案领用单”这条链落地规则：

1. 工具器械只记维护周期，能否领用改由保养结果判定：保养员登记保养回执，
   试用不通过的工具登记复检，打上“待复检”标记。
2. 只有凭有效保养回执才能开出实操器材可用单；仍待复检的工具开不出可用单，
   也就办不成新的实操领用。
3. 培训方案依据可用单办理领用；领出/归还时间用于登记实践环节的实际开设/撤消。
4. 同一工具已有实际领用回执且未归还时，重叠时段不得签发第二张领用单；
   已确认未取走的预约同样占用时段，避免两门课同时抢到同一工具。
5. 按原单归还只解除时段占用，不会顺手抹去工具的复检标记。
6. 被复检或占用挡住的课程，可按替换规则改办备用工具。

状态流转只在本服务内修改，路由层不做业务判断；数据存放在内存 store 的
``tool_maintenance`` / ``tool_availability`` / ``tool_requisition`` 三张表。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.store import store

# 领用单状态：待办=已确认待取走的预约；已领出=实际领用回执；已归还=按原单归还；
# 已替换=课程改办备用工具；已撤消=取消。
REQUISITION_STATUSES = ["待办", "已领出", "已归还", "已替换", "已撤消"]
# 仍占用工具时段的状态：预约（待办）与实际领用（已领出）都挡住重叠签发。
OCCUPYING_STATUSES = ["待办", "已领出"]
AVAILABILITY_STATUSES = ["有效", "已作废"]
MAINTENANCE_STATUSES = ["待复检", "复检通过", "复检不通过"]


def _now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def _parse_moment(value: str) -> datetime:
    """把“YYYY-MM-DD HH:MM”或“YYYY-MM-DD”解析成可比较的时间。"""
    text = str(value or "").strip()
    if not text:
        raise ValueError("时间不能为空")
    for pattern in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, pattern)
        except ValueError:
            continue
    raise ValueError(f"时间格式无法识别：{text}")


def _period_overlaps(
    start_a: str, end_a: str, start_b: str, end_b: str,
) -> bool:
    """两个半开时段是否重叠：开始时间早于对方结束才算占用。"""
    a_start, a_end = _parse_moment(start_a), _parse_moment(end_a)
    b_start, b_end = _parse_moment(start_b), _parse_moment(end_b)
    if a_end <= a_start or b_end <= b_start:
        raise ValueError("领用结束时间必须晚于开始时间")
    return a_start < b_end and b_start < a_end


def _next_id(rows: list[dict[str, Any]]) -> int:
    return max((int(row.get("id", 0)) for row in rows), default=0) + 1


def _find(rows: list[dict[str, Any]], entry_id: int) -> dict[str, Any] | None:
    for row in rows:
        if int(row.get("id", 0)) == entry_id:
            return row
    return None


def _fail(message: str) -> dict[str, Any]:
    return {"ok": False, "message": message}


# ── 汇总读取 ──────────────────────────────────────────────────────

def loan_board() -> dict[str, Any]:
    """领用工作台汇总：复检、可用单、领用待办与时段占用一屏看全。"""
    tools = store.rows("tooling")
    requisitions = store.rows("tool_requisition")
    return {
        "tools": tools,
        "maintenances": store.rows("tool_maintenance"),
        "availability": store.rows("tool_availability"),
        "requisitions": requisitions,
        "summary": {
            "待复检工具": sum(1 for t in tools if t.get("待复检")),
            "有效可用单": sum(
                1 for a in store.rows("tool_availability") if a.get("状态") == "有效"
            ),
            "领用待办": sum(1 for r in requisitions if r.get("状态") == "待办"),
            "实际领出未归还": sum(1 for r in requisitions if r.get("状态") == "已领出"),
        },
    }


def pending_requisitions(training_plan_id: int | None = None) -> list[dict[str, Any]]:
    """培训方案端的领用待办：默认返回待办/已领出的未结清单。"""
    rows = store.rows("tool_requisition")
    rows = [r for r in rows if r.get("状态") in ("待办", "已领出")]
    if training_plan_id is not None:
        rows = [r for r in rows if int(r.get("培训方案ID", 0)) == training_plan_id]
    return rows


def tool_occupancy(tool_id: int) -> list[dict[str, Any]]:
    """某工具当前仍占用时段的领用单（含未取走的预约）。"""
    return [
        r for r in store.rows("tool_requisition")
        if int(r.get("工具ID", 0)) == tool_id and r.get("状态") in OCCUPYING_STATUSES
    ]


# ── 保养端：保养回执与复检登记 ────────────────────────────────────

def register_maintenance(
    tool_id: int,
    *,
    trial_result: str,
    recheck_date: str = "",
    receipt_no: str = "",
    note: str = "",
) -> dict[str, Any]:
    """登记工具保养回执。

    试用不通过且给出复检安排时，工具进入“待复检”；试用通过则解除既往复检标记。
    复检标记独立于领用占用，归还工具不会清掉它。
    """
    tool = store.find("tooling", tool_id)
    if tool is None:
        return _fail(f"工具 {tool_id} 不存在")
    rows = store.rows("tool_maintenance")
    receipt = {
        "id": _next_id(rows),
        "工具ID": tool_id,
        "工具名称": tool.get("工具名称", ""),
        "保养回执号": receipt_no or f"MAINT-{_next_id(rows):04d}",
        "试用结果": trial_result,
        "复检安排": recheck_date,
        "状态": "待复检" if recheck_date else "复检通过",
        "登记时间": _now_text(),
        "备注说明": note,
    }
    rows.append(receipt)
    if recheck_date:
        tool["待复检"] = True
        tool["复检安排"] = recheck_date
        tool["保养回执号"] = receipt["保养回执号"]
        tool["使用状态"] = "待复检"
        message = (
            f"工具 {tool.get('工具名称')} 试用{trial_result}，"
            f"已登记 {recheck_date} 复检，复检前不得办理新的实操领用"
        )
    else:
        tool["待复检"] = False
        tool["复检安排"] = ""
        tool["保养回执号"] = receipt["保养回执号"]
        tool["使用状态"] = "在库"
        message = f"工具 {tool.get('工具名称')} 保养试用{trial_result}，复检标记已解除"
    return {"ok": True, "message": message, "entry": receipt, "tool": tool}


def resolve_recheck(
    maintenance_id: int, *, passed: bool, note: str = "",
) -> dict[str, Any]:
    """登记复检结果：通过才摘掉工具的复检标记；不通过则保持待复检。"""
    receipt = _find(store.rows("tool_maintenance"), maintenance_id)
    if receipt is None:
        return _fail(f"保养回执 {maintenance_id} 不存在")
    tool = store.find("tooling", int(receipt.get("工具ID", 0)))
    if tool is None:
        return _fail("回执对应的工具已不存在")
    if passed:
        receipt["状态"] = "复检通过"
        tool["待复检"] = False
        tool["复检安排"] = ""
        tool["使用状态"] = "在库"
        message = f"工具 {tool.get('工具名称')} 复检通过，复检标记已解除"
    else:
        receipt["状态"] = "复检不通过"
        tool["待复检"] = True
        tool["使用状态"] = "待复检"
        message = f"工具 {tool.get('工具名称')} 复检不通过，继续挂复检标记、停止领用"
    receipt["复检结论时间"] = _now_text()
    if note:
        receipt["备注说明"] = note
    return {"ok": True, "message": message, "entry": receipt, "tool": tool}


# ── 实操器材可用单 ────────────────────────────────────────────────

def issue_availability(
    tool_id: int,
    *,
    valid_from: str,
    valid_to: str,
    maintenance_receipt_no: str = "",
    note: str = "",
) -> dict[str, Any]:
    """根据工具保养回执开出实操器材可用单。

    仍待复检的工具不能开可用单；时段必须合法；同一工具已有有效可用单时先作废。
    """
    tool = store.find("tooling", tool_id)
    if tool is None:
        return _fail(f"工具 {tool_id} 不存在")
    if tool.get("待复检"):
        return _fail(
            f"工具 {tool.get('工具名称')} 仍待复检（{tool.get('复检安排') or '复检安排待定'}），"
            "不能开出实操器材可用单"
        )
    try:
        start, end = _parse_moment(valid_from), _parse_moment(valid_to)
    except ValueError as exc:
        return _fail(str(exc))
    if end <= start:
        return _fail("可用单适用结束时间必须晚于开始时间")

    rows = store.rows("tool_availability")
    for sheet in rows:
        if int(sheet.get("tool_id", 0)) == tool_id and sheet.get("状态") == "有效":
            sheet["状态"] = "已作废"
            sheet["作废时间"] = _now_text()
    sheet = {
        "id": _next_id(rows),
        "tool_id": tool_id,
        "工具名称": tool.get("工具名称", ""),
        "单号": f"AVAIL-{_next_id(rows):04d}",
        "状态": "有效",
        "适用开始": valid_from,
        "适用结束": valid_to,
        "来源保养回执号": maintenance_receipt_no or tool.get("保养回执号", ""),
        "开出说明": note or "保养状态正常，开放实操领用",
        "开出时间": _now_text(),
    }
    rows.append(sheet)
    return {
        "ok": True,
        "message": f"已为 {tool.get('工具名称')} 开出实操器材可用单 {sheet['单号']}",
        "entry": sheet,
    }


def _active_availability(tool_id: int, start: str, end: str) -> dict[str, Any] | None:
    """找出覆盖给定领用时段的有效可用单。"""
    try:
        want_start, want_end = _parse_moment(start), _parse_moment(end)
    except ValueError:
        return None
    for sheet in store.rows("tool_availability"):
        if int(sheet.get("tool_id", 0)) != tool_id or sheet.get("状态") != "有效":
            continue
        try:
            cover_start, cover_end = (
                _parse_moment(sheet["适用开始"]), _parse_moment(sheet["适用结束"])
            )
        except (KeyError, ValueError):
            continue
        if cover_start <= want_start and want_end <= cover_end:
            return sheet
    return None


def void_availability(availability_id: int) -> dict[str, Any]:
    """作废可用单（例如工具复检后停用）。"""
    sheet = _find(store.rows("tool_availability"), availability_id)
    if sheet is None:
        return _fail(f"可用单 {availability_id} 不存在")
    if sheet.get("状态") != "有效":
        return _fail(f"可用单 {sheet.get('单号')} 当前为{sheet.get('状态')}，无需作废")
    sheet["状态"] = "已作废"
    sheet["作废时间"] = _now_text()
    return {"ok": True, "message": f"可用单 {sheet['单号']} 已作废", "entry": sheet}


# ── 培训方案端：实操领用单全流程 ─────────────────────────────────

def apply_requisition(
    tool_id: int,
    training_plan_id: int,
    *,
    start: str,
    end: str,
    note: str = "",
) -> dict[str, Any]:
    """培训方案提交实操领用请求，系统完成领用判定。

    判定顺序：工具/课程存在 → 工具未挂复检标记 → 存在覆盖时段的有效可用单
    → 时段未被其他领用单占用。任一不过即拒签，并给出可执行的替换提示。
    """
    tool = store.find("tooling", tool_id)
    if tool is None:
        return _fail(f"工具 {tool_id} 不存在")
    plan = store.find("training_plan", training_plan_id)
    if plan is None:
        return _fail(f"培训方案 {training_plan_id} 不存在")
    if tool.get("待复检"):
        return _fail(
            f"工具 {tool.get('工具名称')} 仍待复检，标记未解除前不能办成新的实操领用"
        )
    try:
        _parse_moment(start)
        _parse_moment(end)
        _period_overlaps(start, end, start, end)
    except ValueError as exc:
        return _fail(str(exc))

    sheet = _active_availability(tool_id, start, end)
    if sheet is None:
        return _fail(
            f"工具 {tool.get('工具名称')} 在该时段没有有效的实操器材可用单，无法签发领用单"
        )

    rows = store.rows("tool_requisition")
    for existing in rows:
        if int(existing.get("工具ID", 0)) != tool_id:
            continue
        if existing.get("状态") not in OCCUPYING_STATUSES:
            continue
        try:
            blocked = _period_overlaps(
                start, end, existing["领用开始"], existing["领用结束"]
            )
        except ValueError:
            blocked = False
        if blocked:
            return _fail(
                f"工具 {tool.get('工具名称')} 在 {start}~{end} 与领用单 "
                f"{existing.get('单号')}（{existing.get('状态')}）时段重叠，"
                "不得签发第二张领用单；可按替换规则改办备用工具"
            )

    requisition = {
        "id": _next_id(rows),
        "单号": f"REQU-{_next_id(rows):04d}",
        "工具ID": tool_id,
        "工具名称": tool.get("工具名称", ""),
        "培训方案ID": training_plan_id,
        "课程名称": plan.get("课程名称", ""),
        "可用单号": sheet["单号"],
        "状态": "待办",
        "领用开始": start,
        "领用结束": end,
        "领出时间": "",
        "归还时间": "",
        "备用替换": False,
        "原领用单ID": "",
        "签发时间": _now_text(),
        "备注说明": note,
    }
    rows.append(requisition)
    return {
        "ok": True,
        "message": (
            f"课程 {plan.get('课程名称')} 的领用请求已签发 {requisition['单号']}，"
            f"待实际领出（依据可用单 {sheet['单号']}）"
        ),
        "entry": requisition,
    }


def checkout_requisition(requisition_id: int) -> dict[str, Any]:
    """实际领出：待办预约转为实际领用回执，登记实践环节实际开设时间。"""
    requisition = _find(store.rows("tool_requisition"), requisition_id)
    if requisition is None:
        return _fail(f"领用单 {requisition_id} 不存在")
    if requisition.get("状态") != "待办":
        return _fail(
            f"领用单 {requisition.get('单号')} 当前为{requisition.get('状态')}，不能办理领出"
        )
    tool = store.find("tooling", int(requisition.get("工具ID", 0)))
    if tool is not None and tool.get("待复检"):
        return _fail(
            f"工具 {tool.get('工具名称')} 已挂待复检标记，领出前须先完成复检"
        )
    requisition["状态"] = "已领出"
    requisition["领出时间"] = _now_text()
    if tool is not None:
        tool["使用状态"] = "已领出"
    return {
        "ok": True,
        "message": f"领用单 {requisition['单号']} 已实际领出，实践环节按此时段开设",
        "entry": requisition,
    }


def return_requisition(requisition_id: int) -> dict[str, Any]:
    """按原单归还：解除时段占用并撤消实践环节，但不动工具复检标记。"""
    requisition = _find(store.rows("tool_requisition"), requisition_id)
    if requisition is None:
        return _fail(f"领用单 {requisition_id} 不存在")
    if requisition.get("状态") != "已领出":
        return _fail(
            f"领用单 {requisition.get('单号')} 当前为{requisition.get('状态')}，"
            "只有已领出的单据能办理归还"
        )
    tool = store.find("tooling", int(requisition.get("工具ID", 0)))
    requisition["状态"] = "已归还"
    requisition["归还时间"] = _now_text()
    recheck_kept = bool(tool and tool.get("待复检"))
    if tool is not None:
        # 归还只释放占用；复检标记由保养端的复检结论单独管理，这里不能顺手清掉。
        tool["使用状态"] = "待复检" if recheck_kept else "在库"
    return {
        "ok": True,
        "message": (
            f"领用单 {requisition['单号']} 已按原单归还、时段占用已解除"
            + ("；工具仍挂待复检标记，需保养端复检后解除" if recheck_kept else "")
        ),
        "entry": requisition,
        "tool": tool,
    }


def replace_with_backup(requisition_id: int, *, note: str = "") -> dict[str, Any]:
    """按替换规则改办备用工具：原单标记已替换，另签一张备用工具领用单。"""
    original = _find(store.rows("tool_requisition"), requisition_id)
    if original is None:
        return _fail(f"领用单 {requisition_id} 不存在")
    if original.get("状态") not in ("待办", "已领出"):
        return _fail(
            f"领用单 {original.get('单号')} 当前为{original.get('状态')}，已结单不能替换"
        )
    tool = store.find("tooling", int(original.get("工具ID", 0)))
    if tool is None:
        return _fail("原领用单对应的工具已不存在")
    backup_id = tool.get("备用工具ID")
    if not backup_id:
        return _fail(f"工具 {tool.get('工具名称')} 未登记备用工具，无法替换")
    backup = store.find("tooling", int(backup_id))
    if backup is None:
        return _fail("登记的备用工具不存在")
    if backup.get("待复检"):
        return _fail(f"备用工具 {backup.get('工具名称')} 同样待复检，不能承接替换")

    start, end = original["领用开始"], original["领用结束"]
    sheet = _active_availability(int(backup_id), start, end)
    if sheet is None:
        return _fail(f"备用工具 {backup.get('工具名称')} 缺少覆盖该时段的有效可用单")
    rows = store.rows("tool_requisition")
    for existing in rows:
        if (
            int(existing.get("工具ID", 0)) == int(backup_id)
            and existing.get("状态") in OCCUPYING_STATUSES
            and _period_overlaps(start, end, existing["领用开始"], existing["领用结束"])
        ):
            return _fail(
                f"备用工具 {backup.get('工具名称')} 同时段也被 {existing.get('单号')} 占用"
            )

    original["状态"] = "已替换"
    original["替换时间"] = _now_text()
    replacement = {
        "id": _next_id(rows),
        "单号": f"REQU-{_next_id(rows):04d}",
        "工具ID": int(backup_id),
        "工具名称": backup.get("工具名称", ""),
        "培训方案ID": original.get("培训方案ID"),
        "课程名称": original.get("课程名称", ""),
        "可用单号": sheet["单号"],
        "状态": "待办",
        "领用开始": start,
        "领用结束": end,
        "领出时间": "",
        "归还时间": "",
        "备用替换": True,
        "原领用单ID": original["id"],
        "签发时间": _now_text(),
        "备注说明": note or f"按替换规则由 {original.get('单号')} 改办备用工具",
    }
    rows.append(replacement)
    return {
        "ok": True,
        "message": (
            f"原领用单 {original['单号']} 已标记替换，"
            f"课程改办备用工具领用单 {replacement['单号']}"
        ),
        "entry": replacement,
        "replaced": original,
    }


def cancel_requisition(requisition_id: int) -> dict[str, Any]:
    """撤消领用单：仅未实际领出的预约可撤消，撤消即释放时段、撤消实践环节。"""
    requisition = _find(store.rows("tool_requisition"), requisition_id)
    if requisition is None:
        return _fail(f"领用单 {requisition_id} 不存在")
    if requisition.get("状态") != "待办":
        return _fail(
            f"领用单 {requisition.get('单号')} 当前为{requisition.get('状态')}，"
            "已领出的单据请走归还流程"
        )
    requisition["状态"] = "已撤消"
    requisition["撤消时间"] = _now_text()
    return {
        "ok": True,
        "message": f"领用单 {requisition['单号']} 已撤消，时段占用与实践环节同步取消",
        "entry": requisition,
    }
