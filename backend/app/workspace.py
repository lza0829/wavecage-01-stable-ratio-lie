# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


@dataclass
class Stats:
    solve_count: int = 0
    asan_count: int = 0
    drill_count: int = 0
    process_faults: int = 0
    last_solve_ms: float = 0.0
    last_asan_ms: float = 0.0


@dataclass
class WaveWorkspace:
    root: Path
    stats: Stats = field(default_factory=Stats)
    # 每个工况各自留槽：邻工况求解/演练都不能冲掉本工况的红态
    _last_solve_by_case: dict[str, dict[str, Any]] = field(default_factory=dict)
    _last_asan_by_case: dict[str, dict[str, Any]] = field(default_factory=dict)
    _drill_records: list[dict[str, Any]] = field(default_factory=list)
    _bin_normal: Path | None = None
    _bin_asan: Path | None = None

    def __post_init__(self) -> None:
        self.root = Path(self.root)
        self.data = self.root / "data-run"
        self.data.mkdir(parents=True, exist_ok=True)
        self.records = self.data / "records"
        self.solve_dir = self.records / "solve"
        self.asan_dir = self.records / "asan"
        self.drill_dir = self.records / "drill"
        for d in (self.solve_dir, self.asan_dir, self.drill_dir):
            d.mkdir(parents=True, exist_ok=True)
        self.cpp = self.root / "cpp"
        self.build_n = self.cpp / "build-normal"
        self.build_a = self.cpp / "build-asan"
        self._restore_records()

    # ---------- 记录落盘与恢复 ----------

    def _write_record(self, base: Path, scope: str, payload: dict[str, Any]) -> Path:
        scope_dir = base / scope
        scope_dir.mkdir(parents=True, exist_ok=True)
        ts = payload.get("记录时间") or _now()
        # 文件名带时间戳：红态片况与绿态片况天然分得出先后
        path = scope_dir / f"{ts.replace(':', '-')}.json"
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        return path

    def _restore_records(self) -> None:
        def latest_in(base: Path) -> dict[str, dict[str, Any]]:
            out: dict[str, dict[str, Any]] = {}
            if not base.exists():
                return out
            for scope_dir in sorted(base.iterdir()):
                if not scope_dir.is_dir():
                    continue
                files = sorted(scope_dir.glob("*.json"))
                if not files:
                    continue
                try:
                    out[scope_dir.name] = json.loads(files[-1].read_text(encoding="utf-8"))
                except (json.JSONDecodeError, OSError):
                    continue
            return out

        self._last_solve_by_case = latest_in(self.solve_dir)
        self._last_asan_by_case = latest_in(self.asan_dir)
        self._drill_records = []
        if self.drill_dir.exists():
            for scope_dir in sorted(self.drill_dir.iterdir()):
                if not scope_dir.is_dir():
                    continue
                for f in sorted(scope_dir.glob("*.json"))[-20:]:
                    try:
                        self._drill_records.append(json.loads(f.read_text(encoding="utf-8")))
                    except (json.JSONDecodeError, OSError):
                        continue
            self._drill_records.sort(key=lambda r: r.get("记录时间", ""))
            self._drill_records = self._drill_records[-100:]

    def list_solve_records(self, case_id: str, limit: int = 20) -> list[dict[str, Any]]:
        scope = self.solve_dir / case_id
        if not scope.exists():
            return []
        out = []
        for f in sorted(scope.glob("*.json"))[-limit:]:
            try:
                out.append(json.loads(f.read_text(encoding="utf-8")))
            except (json.JSONDecodeError, OSError):
                continue
        return out

    def list_drill_records(self, drill_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        recs = self._drill_records
        if drill_id:
            recs = [r for r in recs if r.get("演练编号") == drill_id]
        return recs[-limit:]

    # ---------- 构建 ----------

    def ensure_builds(self) -> dict[str, bool]:
        ok_n = self._cmake_build(self.build_n, asan=False)
        ok_a = self._cmake_build(self.build_a, asan=True)
        self._bin_normal = self.build_n / "wavecage_run"
        self._bin_asan = self.build_a / "wavecage_run"
        return {"普通编译": ok_n, "净化编译": ok_a}

    def _cmake_build(self, build_dir: Path, asan: bool) -> bool:
        build_dir.mkdir(parents=True, exist_ok=True)
        bin_path = build_dir / "wavecage_run"
        # 二进制已存在且不旧于任一源码/构建脚本时跳过重构建，避免每轮求解都重跑 cmake
        if bin_path.exists():
            newest_src = 0.0
            for scan in (self.cpp / "src", self.cpp / "include",
                         self.cpp / "apps"):
                for f in scan.rglob("*"):
                    if f.is_file():
                        newest_src = max(newest_src, f.stat().st_mtime)
            newest_src = max(newest_src, (self.cpp / "CMakeLists.txt").stat().st_mtime)
            if bin_path.stat().st_mtime >= newest_src:
                return True
        cmake = [
            "cmake",
            "-S",
            str(self.cpp),
            "-B",
            str(build_dir),
            f"-DWAVECAGE_ASAN={'ON' if asan else 'OFF'}",
        ]
        r1 = subprocess.run(cmake, capture_output=True, text=True)
        if r1.returncode != 0:
            return False
        r2 = subprocess.run(
            ["cmake", "--build", str(build_dir), "-j"],
            capture_output=True,
            text=True,
        )
        return r2.returncode == 0 and bin_path.exists()

    def tool_status(self) -> dict[str, bool]:
        # 工具缺失时如实报「缺」，不得让状态接口 500
        gpp_ok = shutil.which("g++") is not None or shutil.which("c++") is not None
        cmake_ok = shutil.which("cmake") is not None
        if gpp_ok and cmake_ok:
            gpp = subprocess.run(["g++", "--version"], capture_output=True, text=True)
            cmake = subprocess.run(["cmake", "--version"], capture_output=True, text=True)
            gpp_ok = gpp.returncode == 0
            cmake_ok = cmake.returncode == 0
        built = self.ensure_builds()
        return {
            "编译器": gpp_ok,
            "构建器": cmake_ok,
            "普通二进制": built["普通编译"],
            "净化二进制": built["净化编译"],
        }

    # ---------- 解析与执行 ----------

    def _parse_kv(self, text: str) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for line in text.splitlines():
            if "=" not in line:
                continue
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
        disp = out.get("位移表", "")
        samples: list[dict[str, Any]] = []
        if disp:
            vals = [float(x) for x in disp.split(",") if x != ""]
            # sample up to 24 points evenly
            n = len(vals)
            step = max(1, n // 24)
            for i in range(0, n, step):
                samples.append({"序号": i, "位移": round(vals[i], 8)})
        yes = lambda s: s == "是"
        return {
            "工况编号": out.get("工况编号", ""),
            "工况标题": out.get("工况标题", ""),
            "总通过": yes(out.get("总通过", "否")),
            "空间步": float(out.get("空间步") or 0),
            "时间步": float(out.get("时间步") or 0),
            "稳定比": float(out.get("稳定比") or 0),
            "稳定比通过": yes(out.get("稳定比通过", "否")),
            "轮廓炸态": yes(out.get("轮廓炸态", "否")),
            "旁路请求": yes(out.get("旁路请求", "否")),
            "初能量": float(out.get("初能量") or 0),
            "末能量": float(out.get("末能量") or 0),
            "能量漂移": float(out.get("能量漂移") or 0),
            "能量通过": yes(out.get("能量通过", "否")),
            "最大对照误差": float(out.get("最大对照误差") or 0),
            "二范对照误差": float(out.get("二范对照误差") or 0),
            "对照通过": yes(out.get("对照通过", "否")),
            "耗时毫秒": float(out.get("耗时毫秒") or 0),
            "耗时通过": yes(out.get("耗时通过", "否")),
            "净化编译": yes(out.get("净化编译", "否")),
            "越界写": yes(out.get("越界写", "否")),
            "格点数": int(float(out.get("格点数") or 0)),
            "摘要": out.get("摘要", ""),
            "位移抽样": samples,
            "原始退出码": None,
        }

    def _run_bin(self, asan: bool, case_id: str, time_limit_ms: float) -> dict[str, Any]:
        self.ensure_builds()
        bin_path = self._bin_asan if asan else self._bin_normal
        assert bin_path is not None
        env = os.environ.copy()
        if asan:
            env["ASAN_OPTIONS"] = "halt_on_error=1:abort_on_error=1:detect_leaks=0"
        t0 = time.perf_counter()
        try:
            proc = subprocess.run(
                [
                    str(bin_path),
                    "--case",
                    case_id,
                    "--format",
                    "kv",
                    "--time-limit-ms",
                    str(time_limit_ms),
                ],
                capture_output=True,
                text=True,
                env=env,
                timeout=max(5.0, time_limit_ms / 1000.0 + 5.0),
            )
        except subprocess.TimeoutExpired:
            self.stats.process_faults += 1
            return {
                "总通过": False,
                "摘要": "求解超时",
                "耗时毫秒": (time.perf_counter() - t0) * 1000,
                "稳定比通过": False,
                "轮廓炸态": False,
                "旁路请求": False,
                "能量通过": False,
                "对照通过": False,
                "耗时通过": False,
                "安检净": False,
                "进程异常": True,
                "位移抽样": [],
            }
        except OSError:
            self.stats.process_faults += 1
            return {
                "总通过": False,
                "摘要": "进程未能启动",
                "耗时毫秒": (time.perf_counter() - t0) * 1000,
                "稳定比通过": False,
                "轮廓炸态": False,
                "旁路请求": False,
                "能量通过": False,
                "对照通过": False,
                "耗时通过": False,
                "安检净": False,
                "进程异常": True,
                "位移抽样": [],
            }

        ms = (time.perf_counter() - t0) * 1000
        text = (proc.stdout or "") + "\n" + (proc.stderr or "")
        asan_hit = bool(
            re.search(r"ERROR: AddressSanitizer|AddressSanitizer:", text)
            or proc.returncode in (66, 1)
            and asan
            and "AddressSanitizer" in text
        )
        # OOB drill: asan should catch
        if asan and ("AddressSanitizer" in text or proc.returncode < 0):
            asan_hit = True

        parsed = self._parse_kv(proc.stdout or "")
        parsed["耗时毫秒"] = round(ms, 3)
        parsed["原始退出码"] = proc.returncode
        # 净化编译下被 AddressSanitizer 主动中止（负退出码）是安检门的预期红，
        # 由「安检净=False」如实反映，不计入求解/安检进程故障。
        sanitizer_abort = asan and proc.returncode < 0 and "AddressSanitizer" in text
        parsed["进程异常"] = proc.returncode < 0 and not sanitizer_abort
        if parsed["进程异常"]:
            self.stats.process_faults += 1

        if asan:
            # clean means no asan report and process not aborted by asan
            clean = (not asan_hit) and proc.returncode >= 0 and "AddressSanitizer" not in text
            # for oob case, clean should be False
            if "越界写" in (proc.stdout or "") and "越界写=是" in (proc.stdout or ""):
                # if asan didn't fire (unlikely with -fsanitize), still mark unclean when oob flag set and returncode!=0
                if asan_hit or proc.returncode != 0:
                    clean = False
            parsed["安检净"] = clean
            parsed["安检说明"] = "内存安检未报非法访问" if clean else "内存安检发现异常或进程非正常结束"
            if asan_hit:
                parsed["总通过"] = False
                parsed["摘要"] = (parsed.get("摘要") or "") + "；安检红"
        else:
            parsed["安检净"] = None
            parsed["安检说明"] = "本次为普通编译，未跑净化安检"

        return parsed

    def solve(self, case_id: str, time_limit_ms: float) -> dict[str, Any]:
        r = self._run_bin(False, case_id, time_limit_ms)
        self.stats.solve_count += 1
        self.stats.last_solve_ms = float(r.get("耗时毫秒") or 0)
        r["记录时间"] = _now()
        r["班次"] = self.shift_snapshot()
        self._last_solve_by_case[case_id] = r
        self._write_record(self.solve_dir, case_id, r)
        return r

    def asan_run(self, case_id: str, time_limit_ms: float) -> dict[str, Any]:
        r = self._run_bin(True, case_id, time_limit_ms)
        self.stats.asan_count += 1
        self.stats.last_asan_ms = float(r.get("耗时毫秒") or 0)
        r["记录时间"] = _now()
        r["班次"] = self.shift_snapshot()
        self._last_asan_by_case[case_id] = r
        self._write_record(self.asan_dir, case_id, r)
        return r

    def record_drill(self, drill: dict[str, Any], solve_r: dict[str, Any],
                     asan_r: dict[str, Any] | None, checks: list[dict[str, Any]],
                     passed: bool) -> dict[str, Any]:
        rec = {
            "演练编号": drill["编号"],
            "演练标题": drill["标题"],
            "工况": drill["工况"],
            "记录时间": _now(),
            "演练通过": bool(passed),
            "核对": checks,
            "求解快照": self._brief(solve_r),
            "安检快照": self._brief(asan_r) if asan_r else None,
            "班次": self.shift_snapshot(),
        }
        self._drill_records.append(rec)
        self._write_record(self.drill_dir, drill["编号"], rec)
        return rec

    @staticmethod
    def _brief(r: dict[str, Any] | None) -> dict[str, Any] | None:
        if not r:
            return None
        keys = (
            "工况编号", "工况标题", "总通过", "稳定比", "稳定比通过", "轮廓炸态",
            "旁路请求", "能量漂移", "能量通过", "最大对照误差", "对照通过",
            "耗时毫秒", "安检净", "安检说明", "记录时间", "摘要",
        )
        return {k: r.get(k) for k in keys if k in r}

    def shift_snapshot(self) -> dict[str, int]:
        return {
            "求解次数": self.stats.solve_count,
            "安检次数": self.stats.asan_count,
            "演练次数": self.stats.drill_count,
        }

    # ---------- 分槽查询 ----------

    def latest_solve(self, case_id: str) -> dict[str, Any] | None:
        return self._last_solve_by_case.get(case_id)

    def latest_asan(self, case_id: str) -> dict[str, Any] | None:
        return self._last_asan_by_case.get(case_id)

    def latest_global(self) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        solves = sorted(self._last_solve_by_case.values(),
                        key=lambda r: r.get("记录时间", ""))
        asans = sorted(self._last_asan_by_case.values(),
                       key=lambda r: r.get("记录时间", ""))
        return (solves[-1] if solves else None), (asans[-1] if asans else None)

    def case_states(self) -> dict[str, dict[str, Any]]:
        ids = set(self._last_solve_by_case) | set(self._last_asan_by_case)
        return {
            cid: {
                "最近求解": self._last_solve_by_case.get(cid),
                "最近安检": self._last_asan_by_case.get(cid),
            }
            for cid in sorted(ids)
        }
