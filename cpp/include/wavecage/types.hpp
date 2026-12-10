#pragma once
#include <cstddef>
#include <string>
#include <vector>

namespace wavecage {

enum class Boundary : int { FixedEnds = 0, FreeRight = 1 };

struct CaseSpec {
  std::string id;
  std::string title_zh;
  double length = 1.0;
  double wave_speed = 1.0;
  int interior_points = 64;
  double dt = 0.005;
  int steps = 80;
  Boundary boundary = Boundary::FixedEnds;
  std::string init_kind; // pluck | sine
  double amp = 0.1;
  double mode = 1.0;
  bool force_oob = false;       // deliberate out-of-range write for drills
  bool ignore_cfl_gate = false; // 坏路径请求旁路稳定比门；仅记录意图，门闩不再因此放行
  double err_limit = 5e-3;
  double energy_drift_limit = 5e-2;
  double cfl_limit = 1.0;
};

struct GateResult {
  bool ok = false;
  double actual = 0.0;
  double limit = 0.0;
  std::string note_zh;
};

struct RunReport {
  std::string case_id;
  bool overall_ok = false;
  double dx = 0.0;
  double dt = 0.0;
  double cfl = 0.0;
  double energy0 = 0.0;
  double energy1 = 0.0;
  double energy_drift = 0.0;
  double max_abs_err = 0.0;
  double l2_err = 0.0;
  double elapsed_ms = 0.0;
  bool asan_build = false;
  bool oob_triggered = false;
  bool cfl_blown = false;        // 推进后轮廓是否炸态（非有限值或峰值相对初态爆涨）
  bool cfl_bypass_asked = false; // 该工况是否请求过稳定比旁路（坏路径证据，仅记录）
  std::vector<double> final_u;
  GateResult gate_cfl;
  GateResult gate_energy;
  GateResult gate_error;
  GateResult gate_time;
  std::string summary_zh;
};

}  // namespace wavecage
