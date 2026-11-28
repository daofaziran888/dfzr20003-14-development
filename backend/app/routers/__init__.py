"""业务路由汇总：所有模块共用一套资源路由，由领域服务完成分派。"""
from __future__ import annotations

from app.routers import cross_module, resource, tool_loan

# Register fixed /api/cross and /api/tool-loan paths before /api/{module}/{entry_id}.
ROUTERS = [cross_module, tool_loan, resource]
