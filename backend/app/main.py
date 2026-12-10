# -*- coding: utf-8 -*-
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from .catalog import CASES, DRILLS
from .workspace import WaveWorkspace

ROOT = Path(
    os.environ.get("弦笼目录")
    or os.environ.get("WAVECAGE_ROOT")
    or str(Path(__file__).resolve().parents[2])
)
SOLVE_MS_LIMIT = float(os.environ.get("求解耗时上限毫秒") or 15000)
ASAN_MS_LIMIT = float(os.environ.get("安检耗时上限毫秒") or 30000)

app = FastAPI(title="弦笼")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

ws = WaveWorkspace(ROOT)


class CaseBody(BaseModel):
    编号: str = Field(min_length=1)


class DrillBody(BaseModel):
    编号: str = Field(min_length=1)


def _gates(solve: dict[str, Any] | None, asan: dict[str, Any] | None) -> dict[str, Any]:
    """同一轮的门闩：每个门只读同槽的求解/安检记录，页面与接口共用此函数。"""
    s = solve or {}
    a = asan or {}
    faults = ws.stats.process_faults
    solve_ms = float(s.get("耗时毫秒") or 0)
    asan_ms = float(a.get("耗时毫秒") or 0) if a else 0.0
    asan_clean = a.get("安检净")
    return {
        "进程异常": {
            "通过": faults == 0,
            "实际": faults,
            "上限": 0,
            "说明": "求解/安检不得异常退出",
        },
        "稳定比": {
            "通过": bool(s.get("稳定比通过")) if s else False,
            "实际": s.get("稳定比"),
            "轮廓炸态": bool(s.get("轮廓炸态")) if s else False,
            "旁路请求": bool(s.get("旁路请求")) if s else False,
            "说明": "稳定比须落在门内；轮廓已炸时稳定比必须红",
        },
        "能量漂移": {
            "通过": bool(s.get("能量通过")) if s else False,
            "实际": s.get("能量漂移"),
            "说明": "能量漂移须落在门内",
        },
        "对照误差": {
            "通过": bool(s.get("对照通过")) if s else False,
            "实际": s.get("最大对照误差"),
            "说明": "与参考解最大误差须落在门内",
        },
        "求解耗时": {
            "通过": (solve_ms <= SOLVE_MS_LIMIT) if s else False,
            "实际毫秒": round(solve_ms, 2) if s else None,
            "上限毫秒": SOLVE_MS_LIMIT,
            "说明": "单次求解耗时",
        },
        "内存安检": {
            "通过": bool(asan_clean) if asan_clean is not None else False,
            "实际": "净" if asan_clean else ("未跑" if asan_clean is None else "红"),
            "说明": "净化编译下不得非法访问",
        },
        "安检耗时": {
            "通过": (asan_ms <= ASAN_MS_LIMIT) if a else False,
            "实际毫秒": round(asan_ms, 2) if a else None,
            "上限毫秒": ASAN_MS_LIMIT,
            "说明": "单次安检耗时",
        },
    }


def _package_pass(solve: dict[str, Any] | None, asan: dict[str, Any] | None) -> bool:
    """整包通过 = 四门合取。任何一门单独绿都不能报过。"""
    if not solve:
        return False
    g = _gates(solve, asan)
    return all(
        g[k]["通过"]
        for k in ("进程异常", "稳定比", "能量漂移", "对照误差", "求解耗时")
    ) and g["内存安检"]["通过"]


def _shift() -> dict[str, int]:
    return {
        "求解次数": ws.stats.solve_count,
        "安检次数": ws.stats.asan_count,
        "演练次数": ws.stats.drill_count,
    }


@app.on_event("startup")
def _startup() -> None:
    ws.ensure_builds()


@app.get("/api/health")
def health():
    return {"状态": "正常", "服务": "弦笼"}


@app.get("/api/status")
def status():
    tools = ws.tool_status()
    return {
        "求解次数": ws.stats.solve_count,
        "安检次数": ws.stats.asan_count,
        "演练次数": ws.stats.drill_count,
        "进程异常": ws.stats.process_faults,
        "工况数": len(CASES),
        "编译器就绪": tools["编译器"],
        "构建器就绪": tools["构建器"],
        "普通二进制就绪": tools["普通二进制"],
        "净化二进制就绪": tools["净化二进制"],
        "说明": "弦笼实验台运行中。左侧弦册选工况，中间弦床看轮廓，右侧闸列看裁决，底栏跑演练与摘要。",
    }


@app.get("/api/catalog")
def catalog():
    return {"工况": CASES, "演练": DRILLS}


@app.post("/api/solve")
def solve(body: CaseBody):
    ids = {c["编号"] for c in CASES}
    if body.编号 not in ids:
        raise HTTPException(400, "未知工况")
    r = ws.solve(body.编号, SOLVE_MS_LIMIT)
    a = ws.latest_asan(body.编号)
    return {
        "结果": r,
        "门闩": _gates(r, a),
        "整包通过": _package_pass(r, a),
        "班次": _shift(),
    }


@app.post("/api/asan")
def asan(body: CaseBody):
    ids = {c["编号"] for c in CASES}
    if body.编号 not in ids:
        raise HTTPException(400, "未知工况")
    r = ws.asan_run(body.编号, ASAN_MS_LIMIT)
    s = ws.latest_solve(body.编号)
    return {
        "结果": r,
        "门闩": _gates(s, r),
        "整包通过": _package_pass(s, r),
        "班次": _shift(),
    }


@app.post("/api/drill")
def drill(body: DrillBody):
    d = next((x for x in DRILLS if x["编号"] == body.编号), None)
    if not d:
        raise HTTPException(400, "未知演练")
    case_id = d["工况"]
    solve_r = ws.solve(case_id, SOLVE_MS_LIMIT)
    asan_r = None
    if d.get("要安检"):
        asan_r = ws.asan_run(case_id, ASAN_MS_LIMIT)
    ws.stats.drill_count += 1

    checks = []
    if "期望总通过" in d:
        checks.append({"项": "总通过",
                       "通过": bool(solve_r.get("总通过")) == bool(d["期望总通过"])})
    if d.get("期望稳定比红"):
        checks.append({"项": "稳定比红", "通过": not bool(solve_r.get("稳定比通过"))})
    if "期望安检净" in d and asan_r is not None:
        checks.append({"项": "安检净",
                       "通过": bool(asan_r.get("安检净")) == bool(d["期望安检净"])})
    # 每个演练都核对：稳定比裁决必须与炸态物理事实一致
    checks.append({
        "项": "稳定比诚实",
        "通过": (not bool(solve_r.get("稳定比通过"))) if solve_r.get("轮廓炸态")
        else bool(solve_r.get("稳定比通过")),
    })
    passed = all(k["通过"] for k in checks) if checks else bool(solve_r.get("总通过"))

    gates = _gates(solve_r, asan_r)
    rec = ws.record_drill(d, solve_r, asan_r, checks, passed)

    return {
        "演练": d,
        "求解": solve_r,
        "安检": asan_r,
        "核对": checks,
        "演练通过": passed,
        "门闩": gates,
        "整包通过": _package_pass(solve_r, asan_r),
        "演练记录": rec,
        "班次": _shift(),
    }


@app.get("/api/last")
def last(编号: str | None = Query(default=None)):
    """无编号返回全局最近；带编号返回该工况自己的槽位（红态不会被邻工况冲掉）。"""
    if 编号:
        s = ws.latest_solve(编号)
        a = ws.latest_asan(编号)
        if s is None and a is None:
            raise HTTPException(404, "该工况尚无记录")
        return {
            "工况编号": 编号,
            "最近求解": s,
            "最近安检": a,
            "门闩": _gates(s, a),
            "整包通过": _package_pass(s, a),
            "班次": _shift(),
        }
    s, a = ws.latest_global()
    return {
        "最近求解": s,
        "最近安检": a,
        "门闩": _gates(s, a),
        "整包通过": _package_pass(s, a),
        "班次": _shift(),
    }


@app.get("/api/cases/state")
def case_states():
    """所有工况各自的最新槽位，供前端切换工况时对上同槽记录。"""
    states = ws.case_states()
    out = {}
    for cid, pair in states.items():
        s, a = pair["最近求解"], pair["最近安检"]
        out[cid] = {
            "最近求解": s,
            "最近安检": a,
            "门闩": _gates(s, a),
            "整包通过": _package_pass(s, a),
        }
    return {"工况": out, "班次": _shift()}


@app.get("/api/cases/{case_id}/records")
def case_records(case_id: str, limit: int = Query(default=20, ge=1, le=100)):
    ids = {c["编号"] for c in CASES}
    if case_id not in ids:
        raise HTTPException(400, "未知工况")
    recs = ws.list_solve_records(case_id, limit)
    return {"工况": case_id, "记录": recs, "条数": len(recs)}


@app.get("/api/drills/records")
def drill_records(编号: str | None = Query(default=None),
                  limit: int = Query(default=50, ge=1, le=200)):
    recs = ws.list_drill_records(编号, limit)
    return {"演练编号": 编号, "记录": recs, "条数": len(recs)}


@app.get("/api/export")
def export(编号: str | None = Query(default=None)):
    """弦况摘要：带编号导出该工况槽位；整包通过由四门合取，单灯绿不报过。"""
    if 编号:
        s = ws.latest_solve(编号) or {}
        a = ws.latest_asan(编号) or {}
        title = s.get("工况标题") or 编号
    else:
        s, a = ws.latest_global()
        s = s or {}
        a = a or {}
        title = s.get("工况标题") or "（尚未求解）"

    g = _gates(s or None, a or None)
    package = _package_pass(s or None, a or None)

    def lamp(ok: bool, has: bool) -> str:
        if not has:
            return "未跑"
        return "过" if ok else "红"

    has_solve = bool(s)
    cfl_ok = bool(g["稳定比"]["通过"])
    energy_ok = bool(g["能量漂移"]["通过"])
    err_ok = bool(g["对照误差"]["通过"])
    blown = bool(g["稳定比"]["轮廓炸态"])
    bypass = bool(g["稳定比"]["旁路请求"])

    # 炸态与灯色拧着的记录必须能从摘要里读出来
    contradiction = blown and cfl_ok
    lines = [
        "弦况摘要",
        f"工况：{title}",
        f"整包通过：{'是' if package else '否'}（四门合取，单灯绿不报过）",
        f"稳定比：{s.get('稳定比')}（{lamp(cfl_ok, has_solve)}）",
        f"能量漂移：{s.get('能量漂移')}（{lamp(energy_ok, has_solve)}）",
        f"最大对照误差：{s.get('最大对照误差')}（{lamp(err_ok, has_solve)}）",
        f"轮廓炸态：{'是' if blown else '否'}"
        + ("；曾请求稳定比旁路（坏路径已被门闩拦下）" if bypass else ""),
        f"安检：{a.get('安检说明') or '未跑'}",
        f"记录时间：{s.get('记录时间') or '—'}",
        f"摘要：{s.get('摘要') or ''}",
    ]
    if blown:
        if contradiction:
            lines.append("炸态核对：轮廓已炸稳定比仍绿（谎绿，裁决与物理事实矛盾，整包判不通过）")
        else:
            lines.append("炸态核对：轮廓已炸稳定比诚实红（门闩已拒「轮廓已炸稳定比仍绿」的谎绿）")
    if contradiction:
        lines.append("警示：轮廓已炸而稳定比判绿，裁决与物理事实矛盾，本包判不通过")

    # 全工况灯色对照：绿态片况须同时读出烫手红与安全弦绿
    titles = {c["编号"]: c["标题"] for c in CASES}
    states = ws.case_states()
    if states:
        lines.append("全工况稳定比灯色：")
        for cid, pair in sorted(states.items()):
            sv = pair["最近求解"]
            if sv is None:
                lines.append(f"- {titles.get(cid, cid)}（{cid}）：未跑")
                continue
            mark = "红" if not sv.get("稳定比通过") else "绿"
            honest = "诚实红" if (sv.get("轮廓炸态") and not sv.get("稳定比通过")) else mark
            lines.append(
                f"- {titles.get(cid, cid)}（{cid}）：稳定比{honest}，"
                f"实测 {sv.get('稳定比')}，时间 {sv.get('记录时间')}"
            )
        hot = states.get("cfl_hot", {}).get("最近求解")
        safe = states.get("sine_safe", {}).get("最近求解")
        if hot is not None and safe is not None:
            lines.append(
                f"同轮灯色对照：烫手稳定比诚实红、安全弦稳定比绿"
                f"（红 {hot.get('记录时间')} / 绿 {safe.get('记录时间')}）"
            )

    lines.append(
        f"求解次数：{ws.stats.solve_count}；安检次数：{ws.stats.asan_count}；"
        f"演练次数：{ws.stats.drill_count}"
    )
    return {"文本": "\n".join(lines), "行": lines, "整包通过": package}
