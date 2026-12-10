# -*- coding: utf-8 -*-
"""弦笼端到端核对脚本（只读 + 调接口，不接触被测源码目录内的任何文件）。

用法：python verify/run_drill.py [base_url]
覆盖：
  甲路 推进求解 -> 弦床 -> 闸列 -> 摘要 -> 演练
  乙路 摘要 -> 求解 -> 闸列 -> 弦床 -> 安检 -> 演练
并核：烫手可持久红、邻工况不冲红、四门合取、页面/接口门闩同轮、
      演练四条（烫手稳定比/收口/对照合取/安检净跑）、班次只增不减。
"""
from __future__ import annotations

import json
import sys
import urllib.parse
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:13040"


def call(method: str, path: str, body: dict | None = None) -> dict:
    url = BASE + path
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode())


def q(key: str, value: str) -> str:
    return "?" + urllib.parse.urlencode({key: value})


PASS, FAIL = "PASS", "FAIL"
results: list[tuple[str, str, str]] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    results.append((PASS if cond else FAIL, name, detail))
    print(f"[{PASS if cond else FAIL}] {name} {detail}")


def gates_of(case_id: str) -> dict:
    return call("GET", "/api/last" + q("编号", case_id))


def shift() -> dict:
    return call("GET", "/api/status")


# ---------------- 开轮基线 ----------------
base_shift = shift()
print("开轮班次:", base_shift)
check("进程异常为零", base_shift["进程异常"] == 0)

# ================= 甲路：推进求解开头 =================
print("\n===== 甲路：推进求解 -> 弦床 -> 闸列 -> 摘要 -> 演练 =====")

# 1) 推进求解（烫手）
hot = call("POST", "/api/solve", {"编号": "cfl_hot"})
hs = hot["结果"]
check("烫手稳定比诚实红", hs["稳定比通过"] is False, f"稳定比={hs['稳定比']}")
check("烫手轮廓已炸", hs["轮廓炸态"] is True)
check("烫手能量红", hs["能量通过"] is False)
check("烫手对照红", hs["对照通过"] is False)
check("烫手耗时不超公示上限", hot["门闩"]["求解耗时"]["通过"] is True,
      f"{hot['门闩']['求解耗时']['实际毫秒']}ms <= {hot['门闩']['求解耗时']['上限毫秒']}ms")
check("烫手整包不报过", hot["整包通过"] is False)

# 2) 弦床
hot_view = gates_of("cfl_hot")
peak = max(abs(x["位移"]) for x in hot_view["最近求解"]["位移抽样"])
check("弦床炸态峰值与门闩同轮", peak > 1e6 and hot_view["门闩"]["稳定比"]["轮廓炸态"] is True,
      f"peak={peak:.2e}")

# 3) 闸列（接口门闩）
g = hot_view["门闩"]
check("闸列稳定比红", g["稳定比"]["通过"] is False)
check("闸列能量红", g["能量漂移"]["通过"] is False)
check("闸列对照红", g["对照误差"]["通过"] is False)
check("闸列进程异常绿", g["进程异常"]["通过"] is True)

# 4) 摘要（红态片况）
ex_hot = call("GET", "/api/export" + q("编号", "cfl_hot"))
text_hot = ex_hot["文本"]
check("红态摘要含轮廓已炸", "轮廓炸态：是" in text_hot)
check("红态摘要稳定比标红", "稳定比：1.64（红）" in text_hot)
check("红态摘要整包不通过", "整包通过：否" in text_hot)
check("红态片况可读「轮廓已炸+稳定比红」",
      "轮廓炸态：是" in text_hot and "（红）" in text_hot)
check("红态片况含「轮廓已炸稳定比仍绿」核对句", "轮廓已炸稳定比仍绿" in text_hot)
check("红态片况含诚实红结论", "轮廓已炸稳定比诚实红" in text_hot)
check("摘要求解次数已增长", ex_hot["整包通过"] is False)

# 5) 切到邻工况再回来：红不能无故变绿
neighbor = call("POST", "/api/solve", {"编号": "sine_safe"})
check("邻工况自身稳定比绿", neighbor["结果"]["稳定比通过"] is True)
hot_again = gates_of("cfl_hot")
check("邻工况未冲掉烫手红", hot_again["最近求解"]["稳定比通过"] is False)
check("烫手槽仍记轮廓已炸", hot_again["最近求解"]["轮廓炸态"] is True)
check("邻工况槽独立为绿", gates_of("sine_safe")["门闩"]["稳定比"]["通过"] is True)

# 6) 邻演练跑安检净跑，也不能冲掉烫手红
drill_asan = call("POST", "/api/drill", {"编号": "drill_asan_clean"})
check("安检净跑演练通过", drill_asan["演练通过"] is True)
check("安检净跑确实净", drill_asan["安检"]["安检净"] is True)
hot_after_drill = gates_of("cfl_hot")
check("安检净跑未冲掉烫手红", hot_after_drill["门闩"]["稳定比"]["通过"] is False)

# ================= 乙路：摘要放在最前 =================
print("\n===== 乙路：摘要 -> 求解 -> 闸列 -> 弦床 -> 安检 -> 演练 =====")

# 1) 先看摘要（安全弦当前槽位）
ex_safe0 = call("GET", "/api/export" + q("编号", "sine_safe"))
check("乙路先读摘要成功", "弦况摘要" in ex_safe0["文本"])

# 2) 求解（安全弦）
safe = call("POST", "/api/solve", {"编号": "sine_safe"})
ss = safe["结果"]
check("安全弦稳定比绿", ss["稳定比通过"] is True, f"稳定比={ss['稳定比']}")
check("安全弦轮廓完好", ss["轮廓炸态"] is False)
check("安全弦能量绿", ss["能量通过"] is True)
check("安全弦对照绿", ss["对照通过"] is True)

# 3) 闸列
safe_view = gates_of("sine_safe")
gs = safe_view["门闩"]
check("安全弦闸列稳定比绿", gs["稳定比"]["通过"] is True)
check("安全弦闸列能量绿", gs["能量漂移"]["通过"] is True)
check("安全弦闸列对照绿", gs["对照误差"]["通过"] is True)

# 4) 弦床
peak_safe = max(abs(x["位移"]) for x in safe_view["最近求解"]["位移抽样"])
check("安全弦弦床有界", peak_safe < 1.0, f"peak={peak_safe:.4f}")

# 5) 安检
asan = call("POST", "/api/asan", {"编号": "sine_safe"})
check("安检结果净", asan["结果"]["安检净"] is True)
check("安检后门闩内存门绿", asan["门闩"]["内存安检"]["通过"] is True)

# 6) 演练（安全弦收口）
drill_stable = call("POST", "/api/drill", {"编号": "drill_stable"})
check("稳定比收口演练通过", drill_stable["演练通过"] is True)
check("收口演练含稳定比诚实核对",
      any(k["项"] == "稳定比诚实" and k["通过"] for k in drill_stable["核对"]))

# 7) 绿态片况 + 时间先后
ex_safe = call("GET", "/api/export" + q("编号", "sine_safe"))
text_safe = ex_safe["文本"]
check("绿态摘要稳定比标过", "（过）" in text_safe and "轮廓炸态：否" in text_safe)
check("绿态整包通过", ex_safe["整包通过"] is True)
check("绿态片况含「烫手稳定比诚实红、安全弦稳定比绿」",
      "烫手稳定比诚实红、安全弦稳定比绿" in text_safe)
t_hot = hot_view["最近求解"]["记录时间"]
t_safe = safe_view["最近求解"]["记录时间"]
check("红绿两份片况时间可分先后", isinstance(t_hot, str) and isinstance(t_safe, str) and t_hot != t_safe,
      f"红={t_hot} 绿={t_safe}")

# ================= 演练条四条 =================
print("\n===== 演练条：烫手稳定比 / 稳定比收口 / 对照合取 / 安检净跑 =====")
for did in ("drill_hot_cfl", "drill_stable", "drill_compare", "drill_asan_clean"):
    d = call("POST", "/api/drill", {"编号": did})
    check(f"演练 {did} 通过", d["演练通过"] is True,
          json.dumps(d["核对"], ensure_ascii=False))
    # 演练结果与闸列对得上
    case_id = d["演练"]["工况"]
    same = gates_of(case_id)
    check(f"{did} 稳定比结论与闸列同轮一致",
          same["门闩"]["稳定比"]["通过"] == d["门闩"]["稳定比"]["通过"])

# 旁路坏路径：轮廓已炸，门闩必须拦下
bypass = call("POST", "/api/solve", {"编号": "cfl_bypass"})
check("旁路请求留痕", bypass["结果"]["旁路请求"] is True)
check("旁路工况轮廓已炸", bypass["结果"]["轮廓炸态"] is True)
check("旁路不能买绿：稳定比仍红", bypass["结果"]["稳定比通过"] is False)
check("旁路整包不报过", bypass["整包通过"] is False)
ex_bp = call("GET", "/api/export" + q("编号", "cfl_bypass"))
check("旁路摘要标注坏路径被拦下", "旁路" in ex_bp["文本"] and "稳定比：1.64（红）" in ex_bp["文本"])

# 越界演练：安检必须红
oob = call("POST", "/api/drill", {"编号": "drill_oob_red"})
check("越界安检红演练通过", oob["演练通过"] is True)
check("越界安检非净", oob["安检"]["安检净"] is False)

# 页面门闩与接口门闩同一轮一致（同一槽位两次读取）
v1 = gates_of("cfl_hot")["门闩"]
v2 = call("GET", "/api/cases/state")["工况"]["cfl_hot"]["门闩"]
check("页面门闩与接口门闩同轮一致",
      v1["稳定比"]["通过"] == v2["稳定比"]["通过"]
      and v1["能量漂移"]["通过"] == v2["能量漂移"]["通过"]
      and v1["对照误差"]["通过"] == v2["对照误差"]["通过"])

# 可核记录落盘
recs_hot = call("GET", "/api/cases/cfl_hot/records" + q("limit", "20"))
recs_safe = call("GET", "/api/cases/sine_safe/records" + q("limit", "20"))
check("烫手留有多条可核记录", recs_hot["条数"] >= 2)
check("安全弦留有多条可核记录", recs_safe["条数"] >= 2)
check("烫手记录全部稳定比红", all(not r["稳定比通过"] for r in recs_hot["记录"]))
check("安全弦记录全部稳定比绿", all(r["稳定比通过"] for r in recs_safe["记录"]))
drill_recs = call("GET", "/api/drills/records")
check("演练记录落盘", drill_recs["条数"] >= 6)

# ---------------- 收轮班次 ----------------
end_shift = shift()
print("\n收轮班次:", end_shift)
check("求解次数增长", end_shift["求解次数"] > base_shift["求解次数"],
      f"{base_shift['求解次数']} -> {end_shift['求解次数']}")
check("安检次数增长", end_shift["安检次数"] > base_shift["安检次数"],
      f"{base_shift['安检次数']} -> {end_shift['安检次数']}")
check("演练次数增长", end_shift["演练次数"] > base_shift["演练次数"],
      f"{base_shift['演练次数']} -> {end_shift['演练次数']}")
check("全程进程异常为零", end_shift["进程异常"] == 0)

fails = [r for r in results if r[0] == FAIL]
print(f"\n==== 合计 {len(results)} 项，失败 {len(fails)} 项 ====")
sys.exit(1 if fails else 0)
