# MJCF 导入的 G1 出生瘫地：自动创建 UMjPDController（UE4.26）

本文记录在 **UE4.26 + CarlaUE4** 中，把 G1（29 自由度，`<motor>` 关节执行器）的 MJCF 导入为蓝图后，PIE 运行时机器人**出生即瘫地**、通过 ZMQ 发送位置目标也站不起来的问题：现象、完整日志、根因分析与修复方案。

> 插件：UnrealRoboticsLab / URLab（`hutb/Unreal/CarlaUE4/Plugins/UnrealRoboticsLab`）
> 模型：`URLab_Bridge/RoboJuDo/assets/robots/g1/g1_29dof_rev_1_0.xml`（29 个 `<motor>`，joint 传动）

---

## 1. 现象

- 从 MJCF 导入 G1 后，生成的机器人蓝图里只有 `MjBody`、`MjGeom`、`MjJoint`、`MjActuator` 等组件，**没有 `UMjPDController`**；
- 把蓝图拖进关卡、PIE 运行后，机器人立刻瘫地，基座高度从约 0.79 m 掉到约 0.1~0.3 m；
- 日志里能看到 `PostSetup`、`29 actuators` 等正常信息，但**没有 `Bound controller` 这一行**；
- 如果客户端发送 `set_gains`，只会收到一条 warning：`has no UMjPDController — set_gains ignored`；
- 修复后日志出现 `Auto-created UMjPDController`、`Seeded 29 position targets from qpos0`；
- 但 **默认增益 `Kp=100 / Kv=5` 对 G1 仍然偏软**，会慢慢瘫下去；客户端发送 `set_gains`（例如 `Kp=300 / Kv=5`）后机器人稳定站立。

---

## 2. 问题日志

### 2.1 修复前：PD 没有被创建

```text
LogURLab: [Setup] 'g1_29dof_rev_1_2' actuators: total=29, defaults=0, registered=29
LogURLab: [mjs_attach] 'g1_29dof_rev_1_2' — Attaching child spec (element=0x...) to world frame with prefix='g1_29dof_rev_1_2_'
LogURLab: [mjs_attach] 'g1_29dof_rev_1_2' — SUCCESS (returned 0x...). Prefix='g1_29dof_rev_1_2_'
LogURLab: AMjArticulation::PostSetup - Found 198 runtime MjComponents for articulation 'g1_29dof_rev_1_2'
LogURLab: AMjArticulation::PostSetup - g1_29dof_rev_1_2 maps (using prefix 'g1_29dof_rev_1_2_'): 29 actuators, 30 joints, 4 sensors, 30 bodies, 0 tendons

（这里没有 "Bound controller 'MjPDController' ..."）
```

ZMQ 客户端发 `set_gains` 时：

```text
LogURLabNet: Warning: ZmqControl: 'g1_29dof_rev_1_2' has no UMjPDController — set_gains ignored; control values use the articulation's direct ctrl path.
```

### 2.2 修复后：自动创建并绑定

```text
LogURLab: AMjArticulation::PostSetup - Auto-created UMjPDController on 'g1_29dof_rev_1_2' for 29 torque actuators
LogURLab: [PDController] Bound 29 actuators with Kp[0]=100.00, Kv[0]=5.00, TorqueLimit[0]=88.0
LogURLab: [PDController] Seeded 29 position targets from qpos0
LogURLab: AMjArticulation::PostSetup - Bound controller 'MjPDController' with 29 actuators
```

### 2.3 默认增益仍然不够（G1 需要客户端调参）

修复后 PD 已经在算力矩，但用默认 `Kp=100 / Kv=5` 时 G1 仍然会慢慢瘫下去。实测基座高度：

```text
默认增益 Kp=100，PIE 一段时间后：base_z ≈ 0.29 m（已瘫）
客户端 set_gains Kp=300 / Kv=5：base_z = 0.990 ~ 0.991 m，持续 100 秒以上稳定
```

客户端日志：

```text
LogURLabNet: ZmqControl: Set PD gains on 'g1_29dof_rev_1_2' — matched 29/29 joints
```

---

## 3. 根因分析

### 3.1 调用链

完整调用链如下。**行号基于当前 hutb `hdd4` 工作区**（submit 仓库可能因未提交改动而偏移，找函数名即可，行号仅用于快速定位）：

```text
MJCF 导入
└─ UMujocoImportFactory::FactoryCreateFile                        // MujocoImportFactory.cpp:66
     └─ UMujocoGenerationAction::GenerateForBlueprint             // MujocoGenerationAction.cpp:83
          └─ MujocoXmlParser 解析 <actuator>，创建 UMjActuator 组件 // MujocoXmlParser.cpp:893-906
               注：这里只创建组件，不创建任何控制器

PIE / BeginPlay（游戏线程，同步执行）
└─ AAMjManager::BeginPlay()                                       // AMjManager.cpp:87
     ├─ Compile()                                                 // 定义 AMjManager.cpp:70，PIE 时在 :137 调用
     │    └─ UMjPhysicsEngine::Compile()                          // MjPhysicsEngine.cpp:207
     │         ├─ PreCompile()                                    // MjPhysicsEngine.cpp:146
     │         │    └─ AMjArticulation::Setup(spec, vfs)          // 调用 MjPhysicsEngine.cpp:170；实现 MjArticulation.cpp:242
     │         │         └─ 各组件 RegisterToSpec → 生成 mjsBody/mjsGeom/mjsActuator
     │         ├─ mj_compile(m_spec, &m_vfs)                      // MjPhysicsEngine.cpp:216
     │         ├─ PostCompile()                                   // 调用 MjPhysicsEngine.cpp:307；实现 :181
     │         │    └─ articulation->PostSetup(model, data)       // 调用 MjPhysicsEngine.cpp:202；实现 MjArticulation.cpp:563
     │         │         ├─ CachedController = FindComponentByClass<UMjArticulationController>()  // :637
     │         │         ├─ 没有控制器 → CreateAutoPDController()  // :660 / 实现 :723
     │         │         │    └─ HasOnlyTorqueJointActuators()    // :682
     │         │         ├─ Bind(m_model, m_data, ActuatorIdMap)  // :665 → MjPDController.cpp:105
     │         │         └─ SeedTargetsFromInitialPose(m_model)   // :673 → MjPDController.cpp:141
     │         └─ mj_step / mj_resetData / mj_forward（预热一步）   // Compile 末尾
     │
     └─ RunMujocoAsync()                                          // AMjManager.cpp:174
          └─ Async(EAsyncExecution::Thread, ...)                  // MjPhysicsEngine.cpp:337
               │  ——— 从这里开始进入独立的物理线程 ———
               └─ while (true) 物理循环                           // MjPhysicsEngine.cpp:345
                    ├─ PreStepCallbacks（ZMQ 在这里收消息、更新目标） // :386-389
                    ├─ Art->ApplyControls()                       // :391-394，实际调用 :393
                    │    └─ AMjArticulation::ApplyControls()      // MjArticulation.cpp:758
                    │         ├─ 有控制器 → CachedController->ComputeAndApply(...)  // :806-808
                    │         │    └─ MjPDController.cpp:160 → d->ctrl             // :204-206
                    │         └─ 没有控制器 → 直接写 d->ctrl       // :812-821（原 bug 路径）
                    ├─ mj_step()                                  // :396-402
                    └─ PostStepCallbacks（传感器广播）              // :404-407
```

#### 关键点：为什么导入的蓝图里没有控制器

`MujocoXmlParser` 只负责把 MJCF 的 body/geom/joint/actuator 转成蓝图组件，**从不创建 `UMjPDController`**。控制器是运行时由 `AMjArticulation::PostSetup` 补出来的——它发生在 `AAMjManager::BeginPlay → Compile → PostCompile` 之后，可以理解为“关节体出生时”。

---

## 4. 解决方案

### 4.1 核心修复：PostSetup 自动创建并绑定

文件：`Source/URLab/Private/MuJoCo/Core/MjArticulation.cpp`（`AMjArticulation::PostSetup`）

新增属性（`MjArticulation.h:144`，可在蓝图 Details 里关闭）：

```cpp
/** 没有控制器时，是否为力矩型关节自动创建 UMjPDController。 */
UPROPERTY(EditAnywhere, BlueprintReadWrite, Category="MuJoCo|Controllers")
bool bAutoCreatePDController = true;
```

`PostSetup` 中（`MjArticulation.cpp:637` 起）：

```cpp
// 找到手工添加的控制器（PD、直通或用户自定义）
CachedController = FindComponentByClass<UMjArticulationController>();

// 自动创建的控制器跟随属性/模型状态：
// 属性被关闭、或重新编译后模型不再满足条件时，移除它并恢复直通控制。
// 用户手工添加的控制器（bAutoCreated=false）永远不会被移除。
if (UMjPDController* AutoCtrl = Cast<UMjPDController>(CachedController))
{
    if (AutoCtrl->bAutoCreated && (!bAutoCreatePDController || !HasOnlyTorqueJointActuators()))
    {
        AutoCtrl->DestroyComponent();
        CachedController = nullptr;
    }
}

// 导入的机器人蓝图默认没有控制器：没有控制器时，
// ApplyControls() 会把位置目标直接写进 d->ctrl；
// 对力矩型（motor）执行器而言这等于力矩指令，机器人会立即瘫倒。
if (!CachedController && bAutoCreatePDController)
{
    CachedController = CreateAutoPDController();      // :660
}

if (CachedController)
{
    CachedController->Bind(m_model, m_data, ActuatorIdMap);   // :665

    // 自动控制器第一次绑定后保持出生姿态：
    // qpos0（MJCF joint ref）可能不是全零
    if (UMjPDController* AutoCtrl = Cast<UMjPDController>(CachedController))
    {
        if (AutoCtrl->bAutoCreated)
        {
            AutoCtrl->SeedTargetsFromInitialPose(m_model);    // :673
        }
    }
}
```

`CreateAutoPDController()`（`MjArticulation.cpp:723`）：

```cpp
UMjPDController* AMjArticulation::CreateAutoPDController()
{
    if (!HasOnlyTorqueJointActuators())
    {
        // Verbose 级别：默认日志看不到，需要 Log LogURLab Verbose
        return nullptr;
    }

    // RF_Transient：运行时补出来的控制器，不保存进关卡/蓝图
    UMjPDController* PDCtrl = NewObject<UMjPDController>(
        this, MakeUniqueObjectName(this, UMjPDController::StaticClass(), TEXT("MjPDController")), RF_Transient);
    PDCtrl->bAutoCreated = true;
    PDCtrl->RegisterComponent();

    if (!PDCtrl->IsRegistered())
    {
        UE_LOG(LogURLab, Warning, TEXT("Failed to register auto-created UMjPDController on '%s'"), *GetName());
        return nullptr;
    }
    return PDCtrl;
}
```

注册（`RegisterComponent`）很重要：`ZmqControlSubscriber` 处理 `set_gains` 时用的是 `FindComponentByClass<UMjPDController>()`，未注册的组件找不到。

### 4.2 控制器内部：力矩上限、播种与 PD 律

文件：`Source/URLab/Private/MuJoCo/Components/Controllers/MjPDController.cpp`

**1）按模型推导力矩上限**（`ResolveModelTorqueLimit`，`:43`）

读取优先级：

```text
jnt_actfrcrange[6*jnt] / [6*jnt+1]        // 关节空间（joint 传动最直接）
actuator_forcerange * |gear|              // pre-gear 的力 → 关节力矩
actuator_ctrlrange * |gear * gain|        // ctrl 空间 → 关节力矩
DefaultTorqueLimit                        // 都没有时兜底
```

只有自动创建的控制器（`bAutoCreated=true`）采用模型上限；手工添加的控制器保持 `DefaultTorqueLimit`。

**2）出生姿态播种**（`SeedTargetsFromInitialPose`，`:141`）

```cpp
for (const FActuatorBinding& B : Bindings)
{
    const float Initial = (float)Model->qpos0[B.QposAddr];
    B.Component->SetControl(Initial);        // UI 控制源
    B.Component->SetNetworkControl(Initial); // ZMQ 控制源
}
```

这样 PIE 一开始就不会被拉向“全零目标”，而是保持 MJCF 的出生姿态。

**3）PD 律与 ctrl 换算**（`ComputeAndApply`，`:160`）

```cpp
float Target = B.Component->ResolveDesiredControl(Source);
// 目标先按 jnt_range 限幅（与 position actuator 的 ctrlrange 行为一致）

float Torque = kp * (Target - Pos) - kv * Vel;
Torque = FMath::Clamp(Torque, -limit, limit);

// MuJoCo: actuator_force = gain * ctrl，joint_force = gear * actuator_force
// 所以 ctrl = torque / (gear * gain)
const double CtrlToJointForce = m->actuator_gear[id * 6] * Gain;
d->ctrl[id] = Torque / CtrlToJointForce;
```

Kp/Kv 默认值为 `DefaultKp=100`、`DefaultKv=5`（`MjPDController.h:65/69`），力矩上限默认 `DefaultTorqueLimit=200`（`:73`）。

其中对应参数太小或太大的影响
1. Kp：刚度
太小：关节软，重力一压就下垂，站不住
合适：误差小，保持出生姿态
太大：关节过刚，接触/离散时间步下可能振荡，甚至把机器人弹倒
2. Kv：阻尼
太小：弹簧没有阻尼，关节会来回晃、弹跳
合适：运动时刹车，减少过冲
太大：反应迟钝、过阻尼；极端情况下也可能引入数值不稳定
Kv 不直接决定“能不能撑住”，但决定“撑住的过程稳不稳”。

3. torque_limit：最大出力
即使 Kp 很大，PD 算出的力矩也会被限幅：
太小：比如 limit=10 Nm，但髋关节需要 20 Nm 才能撑住 → 无论 Kp 多大都站不住
合适：模型允许的 88/139/50 Nm，足够对抗重力
太大：可能动作过猛、接触不稳定


### 4.3 ZMQ：`set_gains` 不再静默

文件：`Source/URLab/Private/MuJoCo/Net/ZmqControlSubscriber.cpp`

处理 `set_gains` 时（`:298` 起）：

没有 PD 时不再悄悄忽略，而是说明为什么没生效
```cpp
UMjPDController* PDCtrl = Art->FindComponentByClass<UMjPDController>();
if (!PDCtrl)
{
    // 按关节体只提示一次
    if (!WarnedMissingPDController.Contains(Art->GetName()))
    {
        WarnedMissingPDController.Add(Art->GetName());
        UE_LOG(LogURLabNet, Warning,
            TEXT("ZmqControl: '%s' has no UMjPDController — set_gains ignored; "
                 "control values use the articulation's direct ctrl path. ..."),
            *Art->GetName());
    }
    continue;
}
...
PDCtrl->SetGains(NewKp, NewKv, NewTorqueLimits);
PDCtrl->bEnabled = true;
```

### 4.4 `set_gains.py` 用法

文件：`URLab_Bridge/scripts/send_gains.py`

作用：通过 ZMQ 向指定 articulation 周期发送 `set_gains`，自动发现关节体前缀，并打印 `base_z` 便于观察是否站稳。。

**1）基本运行**

```bash
cd hdd4/hutb/Unreal/CarlaUE4/Plugins/UnrealRoboticsLab/URLab_Bridge
python3 scripts/send_gains.py
```

默认值：`--kp 300`、`--kv 5`、`--limit 88`、`--match g1_29dof`、`--rate 0.25`、`--duration 0`（一直运行到 Ctrl+C）。

**2）常用参数**

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| `--kp` | 300 | 位置增益 |
| `--kv` | 5 | 速度增益 |
| `--limit` | 88 | 每个关节的力矩上限（Nm） |
| `--match` | `g1_29dof` | 用来选择 articulation 前缀的子串 |
| `--xml` | 自带 G1 模型 | 从 MJCF 的 `<actuator joint=...>` 读取关节名 |
| `--joints` | 空 | 逗号分隔的关节名；覆盖 `--xml` |
| `--duration` | 0 | 运行秒数；0 表示一直运行 |
| `--rate` | 0.25 | 两次 `set_gains` 之间的间隔（秒） |
| `--state-endpoint` | `tcp://127.0.0.1:5555` | 状态流地址 |
| `--control-endpoint` | `tcp://127.0.0.1:5556` | 控制地址 |

**3）常用命令**

```bash
# 默认 G1 增益
python3 scripts/send_gains.py

# 复现默认 Kp=100 的瘫地现象
python3 scripts/send_gains.py --kp 100 --kv 5

# 只跑 30 秒
python3 scripts/send_gains.py --duration 30

# 换机器人：改 --match，并从对应 MJCF 读关节名
python3 scripts/send_gains.py --match your_robot --xml /path/to/your_robot.xml --kp 100 --kv 5 --limit 50

# 直接指定关节名，不提供 XML
python3 scripts/send_gains.py --match my_robot --joints joint1,joint2 --kp 80 --kv 2 --limit 30
```

**4）操作顺序**

1. 另开一个终端运行脚本（保持运行）
2. 在编辑器里 PIE
3. 按 `P` 让 MuJoCo 开始播放（默认是暂停的）
4. 脚本会自动发现新的 articulation 名字，每 0.25 秒发送一次
5. 编辑器日志确认：

```text
ZmqControl: Set PD gains on 'g1_29dof_rev_1_2' — matched 29/29 joints
```

6. 脚本输出：

```text
[   0.0s] articulation: g1_29dof_rev_1_2
[   1.0s] base_z = 0.991 m  prefix=g1_29dof_rev_1_2
```

如果机器人已经倒地，先停止 PIE，让脚本继续运行，再重新 Play；脚本会自动跟上新的前缀。

**5）注意**

- 脚本只发增益，不发位置目标；目标由 `qpos0` 播种或客户端 `/control` 提供
- 所有关节使用同一组 `kp/kv/limit`；
- 只有存在 `UMjPDController` 的力矩/关节模型才会生效；position/肌肉模型会打 warning
- 一次运行只服务一个 articulation；多机器人就多开几个进程，用不同的 `--match`

---


## 总结

问题的本质不是 PD 算法写错了，而是**导入的机器人蓝图里根本没有控制器**：`MujocoXmlParser` 只创建执行器组件，`PostSetup` 以前只“查找并绑定”，找不到就保持为空。没有控制器时，`ApplyControls` 把 ZMQ 的位置目标直接写进 `d->ctrl`；对 G1 的 `<motor>` 来说 `d->ctrl` 是力矩，于是机器人出生即瘫地。

修复方式是在 `AMjArticulation::PostSetup` 里检测到“没有控制器且模型是纯力矩关节执行器”时，自动创建并注册 `UMjPDController`，绑定执行器、按模型推导力矩上限（通过xml中所给的参数，来分别计算关节级、执行器级、控制范围的力矩，比对出最小值，从而得到力矩的上限。这些力矩都没给出的话，就用默认的200）、用 `qpos0` 播种目标（为了防止一开始模型就乱动，同样也是ml中所给的参数）；每步由 `ComputeAndApply` 把位置目标换算成力矩。默认增益是保守兜底，G1 这类人形机器人需要客户端通过 `set_gains` 提供合适增益（实测 `Kp=300 / Kv=5` 可稳定站立）。
