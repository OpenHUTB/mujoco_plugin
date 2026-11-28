"""
6-DOF 各向异性阻力测试（UnderwaterSimulation.test_anisotropic_drag）的单元测试

运行：
    cd src/underwater
    python -m pytest tests/ -v

需要 MuJoCo 与 matplotlib（未安装时自动跳过）。
带机械臂的装配体不存在时，会像 underwater_sim.py 一样自动生成（不纳入版本控制）。
"""

import json
import os
import sys

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

pytest.importorskip("mujoco")
pytest.importorskip("matplotlib")

from underwater_sim import (UnderwaterSimulation, _DEFAULT_CONFIG,  # noqa: E402
                            _DEFAULT_MODEL, _HERE)

PULSE_END = 0.1  # 与 test_anisotropic_drag 中的脉冲时长一致


@pytest.fixture(scope="module", params=[
    _HERE / "data" / "rov_base.xml",   # 单独的 ROV 本体
    _DEFAULT_MODEL,                    # ROV + 机械臂：整机质心偏离本体质心
], ids=["rov_base", "rov_with_arm"])
def drag_results(request, tmp_path_factory):
    """关闭洋流，只保留流体阻尼，运行一次全部脉冲场景"""
    with open(_DEFAULT_CONFIG, encoding="utf-8") as f:
        config = json.load(f)
    config["ocean_current"] = {"enabled": False}
    config_path = tmp_path_factory.mktemp("drag") / "config.json"
    config_path.write_text(json.dumps(config), encoding="utf-8")

    sim = UnderwaterSimulation(config_path=config_path, model_path=request.param)
    return {label: (np.asarray(t), np.asarray(v))
            for label, (t, v) in sim.test_anisotropic_drag().items()}


def test_all_scenarios_are_run(drag_results):
    assert len(drag_results) == 3


@pytest.mark.parametrize("index", [0, 1, 2])
def test_pulse_accelerates_along_applied_force(drag_results, index):
    """脉冲期间速度应沿施加的力 / 力矩方向增长，并在撤销脉冲时达到峰值"""
    t, v = list(drag_results.values())[index]
    peak = int(np.argmax(v))
    assert v[peak] > 0.1
    assert t[peak] == pytest.approx(PULSE_END, abs=0.02)


@pytest.mark.parametrize("index", [0, 1, 2])
def test_velocity_decays_under_fluid_damping(drag_results, index):
    """撤销脉冲后只剩流体阻尼：速度不反向、不再增长，且明显衰减"""
    t, v = list(drag_results.values())[index]
    peak = float(np.max(v))
    after = v[t > PULSE_END + 0.01]
    assert np.all(after >= 0.0)
    assert np.all(after <= peak)
    assert after[-1] < 0.5 * peak
