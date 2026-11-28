"""
PID 深度控制器 (depth_controller.PIDDepthController) 单元测试

运行：
    cd src/underwater
    python -m pytest tests/ -v

最后一个仿真测试需要 MuJoCo 与 matplotlib（未安装时自动跳过），其余测试不依赖第三方库。
"""

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from depth_controller import PIDDepthController

DT = 0.002


def _controller():
    return PIDDepthController(kp=1500.0, ki=10.0, kd=800.0)


def test_first_step_has_no_derivative_kick():
    """首步没有上一步误差，输出只含比例与积分项，不会因 error/dt 冲到限幅"""
    pid = _controller()
    error = -0.5
    thrust = pid.compute(target_depth=-1.5, current_depth=-1.0, dt=DT)
    assert thrust == pytest.approx(pid.kp * error + pid.ki * error * DT)
    assert abs(thrust) < pid.max_thrust


def test_derivative_uses_previous_error():
    pid = _controller()
    pid.compute(target_depth=-1.5, current_depth=-1.0, dt=DT)
    thrust = pid.compute(target_depth=-1.5, current_depth=-1.001, dt=DT)
    error = -0.499
    expected = (pid.kp * error + pid.ki * (-0.5 + error) * DT
                + pid.kd * (error - (-0.5)) / DT)
    assert thrust == pytest.approx(expected)


def test_reset_restores_initial_state():
    pid = _controller()
    first = pid.compute(target_depth=-1.5, current_depth=-1.0, dt=DT)
    for _ in range(100):
        pid.compute(target_depth=-1.5, current_depth=-1.2, dt=DT)

    pid.reset()
    assert pid.integral_error == 0.0
    assert pid.compute(target_depth=-1.5, current_depth=-1.0, dt=DT) == pytest.approx(first)


def test_hover_test_is_repeatable(tmp_path):
    """连续两次悬浮测试互不影响：第二次不继承第一次的积分项与上一步误差"""
    pytest.importorskip("mujoco")
    pytest.importorskip("matplotlib")
    from underwater_sim import UnderwaterSimulation, _DEFAULT_CONFIG, _HERE

    with open(_DEFAULT_CONFIG, encoding="utf-8") as f:
        config = json.load(f)
    config["ocean_current"] = {"enabled": False}
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps(config), encoding="utf-8")

    sim = UnderwaterSimulation(config_path=config_path,
                               model_path=_HERE / "data" / "rov_base.xml")
    t1, z1 = sim.run_hover_test(target_depth=-1.5, duration=3.0)
    t2, z2 = sim.run_hover_test(target_depth=-1.5, duration=3.0)
    assert t1 == t2
    assert z1 == z2
