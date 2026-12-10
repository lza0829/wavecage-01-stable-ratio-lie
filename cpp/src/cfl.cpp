#include "wavecage/cfl.hpp"

#include <cmath>

namespace wavecage {

double compute_cfl(double c, double dt, double dx) {
  if (dx <= 0.0) return 1e9;
  return std::abs(c * dt / dx);
}

GateResult check_cfl(double cfl, double limit, bool ignore_gate) {
  // 稳定比裁决只看物理事实：超门即红。ignore_gate 仅记录坏路径意图，
  // 绝不能把超门判成通过——否则会出现「轮廓已炸、稳定比仍绿」的谎绿。
  (void)ignore_gate;
  GateResult g;
  g.actual = cfl;
  g.limit = limit;
  g.ok = cfl <= limit + 1e-12;
  if (g.ok) {
    g.note_zh = "稳定比未超门";
  } else if (ignore_gate) {
    g.note_zh = "稳定比超门（旁路坏路径已被门闩拦下），推进不可信";
  } else {
    g.note_zh = "稳定比超门，推进不可信";
  }
  return g;
}

}  // namespace wavecage
