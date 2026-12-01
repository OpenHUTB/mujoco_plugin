# MuJoCo 编译报错：mesh '...' not found in geom（UE4.26）

本文记录在 **UE4.26 + CarlaUE4（hutb 工程）** 中，PIE 运行从 MJCF 导入的机器人（凡是包含 `<geom type="mesh">` 的模型）时，`mj_compile` 报 `mesh '...' not found in geom N`、物理线程不启动的问题：现象、完整日志、根因分析与修复方案。

> 插件：UnrealRoboticsLab / URLab（`hutb/Unreal/CarlaUE4/Plugins/UnrealRoboticsLab`）

---

## 1. 现象

- 编辑态一切正常：XML 能导入，蓝图和网格能显示、能拖进关卡；
- **PIE / 场景编译时弹出编译失败对话框**，日志报某个 mesh 不存在（下图以 MS-Human-700 为例，其他含 mesh 的模型表现相同）：

  ![PIE 编译失败示例：mesh 不存在](../img/mujoco_mesh_not_found_ms_human.png)

  ```text
  MuJoCo compile failed:

  Error: mesh '<Articulation>_<mesh>' not found in geom <N>
  Element name '<Articulation>_Geom_Mesh<X>', id <N>
  ```
- 日志随后出现 `Skipping RunMujocoAsync: m_model or m_data is invalid.`，物理循环不启动，机器人不动；
- 对**所有带 `<geom type="mesh">` 的模型**成立；报错里的 mesh 名带 articulation 实例前缀（`<Articulation>_`），说明是在编译共享 mjModel 时找不到该 articulation 注册的网格资产。

---

## 2. 问题日志

```text
LogURLab: [Setup] '<Articulation>' actuators: total=<N>, defaults=<D>, registered=<R>
LogURLab: [mjs_attach] '<Articulation>' — Attaching child spec (element=0x...) to world frame with prefix='<Articulation>_'
LogURLab: [mjs_attach] '<Articulation>' — SUCCESS (returned 0x...). Prefix='<Articulation>_'
LogURLab: Compiling MuJoCo model
LogURLab: Error: Model compilation failed: Error: mesh '<Articulation>_<mesh>' not found in geom <N>
Element name '<Articulation>_Geom_Mesh<X>', id <N>
LogURLab: Error: Skipping RunMujocoAsync: m_model or m_data is invalid.
```

实际案例（MS-Human-700，场景里先被编译到的模型先报）：

```text
LogURLab: [Setup] 'MS-Human-700_2' actuators: total=701, defaults=1, registered=700
LogURLab: Compiling MuJoCo model
LogURLab: Error: Model compilation failed: Error: mesh 'MS-Human-700_2_r_pelvis' not found in geom 1
LogURLab: Error: Skipping RunMujocoAsync: m_model or m_data is invalid.
```

---

## 3. 根因分析

### 3.1 调用链

完整调用链如下。**行号基于当前 hutb `hdd4` 工作区**（submit 仓库可能因未提交改动而偏移，找函数名即可，行号仅用于快速定位）：

```text
点击 Play / 手动 CompileModel()
└─ AAMjManager::BeginPlay()                                          // AMjManager.cpp:87
     └─ Compile()                                                    // 定义 AMjManager.cpp:70，PIE 时在 AMjManager.cpp:137 调用
          └─ UMjPhysicsEngine::Compile()                             // MjPhysicsEngine.cpp:207
               ├─ PreCompile()                                       // MjPhysicsEngine.cpp:146
               │    遍历关卡所有 Actor，按类型进入三个并列分支：
               │    ├─ UMjQuickConvertComponent::Setup(spec, vfs)    // 调用 MjPhysicsEngine.cpp:165；实现 MjQuickConvertComponent.cpp:132
               │    │    └─ 内部同样 new FMujocoSpecWrapper → PrepareMeshForMuJoCo()
               │    ├─ AMjArticulation::Setup(spec, vfs)             // 调用 MjPhysicsEngine.cpp:170；实现 MjArticulation.cpp:242
               │    │    ├─ 根 body：UMjBody::Setup(nullptr, nullptr, m_wrapper)
               │    │    │        // 调用 MjArticulation.cpp:362；实现 MjBody.cpp:95
               │    │    │    └─ 遍历 body 的直接子组件：
               │    │    │         ├─ [mesh geom] Wrapper->PrepareMeshForMuJoCo(SMC, ...)   // MjBody.cpp:183
               │    │    │         └─ SpecElem->RegisterToSpec(*Wrapper, BodyToAttachTo)    // MjBody.cpp:195 / MjBody.cpp:200
               │    │    │              └─ UMjGeom::RegisterToSpec()                         // MjGeom.cpp:533
               │    │    │                   ├─ 再次 PrepareMeshForMuJoCo()                  // MjGeom.cpp:613（hull 回退 MjGeom.cpp:593）
               │    │    │                   └─ ExportTo() → geom->meshname = ...            // MjGeom.cpp:244，写 meshname 在 MjGeom.cpp:277
               │    │    ├─ 根 frame：UMjFrame::Setup(...)          // MjArticulation.cpp:369；实现 MjFrame.cpp:42
               │    │    │    └─ 子组件接口注册                     // MjFrame.cpp:87
               │    │    └─ worldbody 直属子组件（floor、worldbody 级 site 等）：
               │    │         SpecElem->RegisterToSpec(*Wrapper, ChildWorld)                 // MjArticulation.cpp:387
               │    └─ AMjHeightfieldActor::Setup(spec, vfs)         // 调用 MjPhysicsEngine.cpp:175；实现 AMjHeightfieldActor.cpp:215
               ├─ mj_compile(m_spec, &m_vfs)                        // MjPhysicsEngine.cpp:213
               │    └─ 检查每个 geom 的 meshname 是否存在于 mesh 资产表 → 缺失则报 "mesh '...' not found"
               └─ PostCompile()                                      // 调用 MjPhysicsEngine.cpp:304；实现 MjPhysicsEngine.cpp:181
                    ├─ 各 articulation 的 PostSetup(model, data)     // 调用 MjPhysicsEngine.cpp:202；实现 MjArticulation.cpp:563
                    └─ 只有编译成功才会走到这里（所以修复前也没有 Auto-created UMjPDController 日志）
```

两个容易找不到的点：

1. **机器人身体上的 geom 不是直接从 `AMjArticulation::Setup()` 注册的**——中间隔着 `UMjBody::Setup()`（`MjBody.cpp:95`），再由它对子组件做接口调用（`MjBody.cpp:195 / MjBody.cpp:200`）；
2. `SpecElem` 是 `IMjSpecElement*` 接口指针，按组件实际类型分发：是 `UMjGeom` 才进入 `UMjGeom::RegisterToSpec()`（`MjGeom.cpp:533`）。所以代码里搜不到“`AMjArticulation::Setup` 里直接调用 `UMjGeom::RegisterToSpec`”，它来自 `UMjBody::Setup` 里的 `SpecElem->RegisterToSpec(...)`。

#### `SpecElem->RegisterToSpec` 是怎么调到 `UMjGeom::RegisterToSpec` 的

这是 **Unreal 接口（UINTERFACE）+ C++ 虚函数**分发，不是直接调用：

1）接口声明（`MjSpecElement.h:35` 起，纯虚函数在 `:60`）：

```cpp
UINTERFACE(MinimalAPI)
class UMjSpecElement : public UInterface { GENERATED_BODY() };

class URLAB_API IMjSpecElement
{
    GENERATED_BODY()
public:
    // 纯虚函数，具体实现由各个组件类提供
    virtual void RegisterToSpec(FMujocoSpecWrapper& Wrapper, mjsBody* ParentBody = nullptr) = 0;
};
```

2）调用点（`MjBody.cpp`）：

```cpp
IMjSpecElement* SpecElem = Cast<IMjSpecElement>(CurrentComponent);   // MjBody.cpp:169 取接口指针
...
if (UMjComponent* MjComp = Cast<UMjComponent>(CurrentComponent))     // MjBody.cpp:190
{
    if (!MjComp->bIsDefault)
    {
        SpecElem->RegisterToSpec(*Wrapper, BodyToAttachTo);          // MjBody.cpp:195  geom 走这里
    }
}
else
{
    SpecElem->RegisterToSpec(*Wrapper, BodyToAttachTo);              // MjBody.cpp:200  非 UMjComponent 的接口实现
}
```

`SpecElem` 的动态类型是 `UMjGeom`，`SpecElem->RegisterToSpec(...)` 通过接口虚表命中 `UMjGeom::RegisterToSpec`（`MjGeom.cpp:533`）；如果子组件是 `UMjSite`、`UMjJoint` 等，就进入各自的实现。


3）怎么判断一个函数是不是虚函数：

看声明里的几个记号：

| 记号 | 含义 |
| --- | --- |
| `virtual` | 是虚函数；通过基类/接口指针调用会分派到派生类实现（vtable） |
| `= 0` | 纯虚函数：接口不提供实现，派生类必须实现 |
| `override` | 派生类声明“覆盖了基类虚函数”，编译器会校验签名 |
| `final` | 覆盖到此为止，之后的派生类不能再覆盖 |

对照本节的例子：

- `IMjSpecElement::RegisterToSpec(...) = 0`（`MjSpecElement.h:60`）——纯虚，接口只声明；
- `UMjComponent::RegisterToSpec(...) override`（`MjComponent.h:65`）——实现接口；
- `UMjGeom::RegisterToSpec(...) override`（`MjGeom.h:367`，实现 `MjGeom.cpp:533`）——覆盖。

在 IDE / 命令行里确认：

- 在函数名上“转到定义”，看声明里有没有 `virtual` / `= 0`；
- 想看谁实现了它：用“转到实现 / 查找所有引用”，或

  ```bash
  grep -rn 'RegisterToSpec' Source/URLab/Public Source/URLab/Private | grep -E 'virtual|override|= 0'
  ```

导入阶段只创建资产、不生成 mjModel，因此不会报错：

```text
.xml 拖入 Content Browser
  └─ UMujocoImportFactory::FactoryCreateFile                            // MujocoImportFactory.cpp:66
       └─ UMujocoGenerationAction::GenerateForBlueprint                 // MujocoGenerationAction.cpp:83
            创建 AMjArticulation 蓝图 + SCS 组件 + Viz_* 网格组件
```

---

## 4. 解决方案

### 4.1 核心修复：删除死守卫

文件：`Source/URLab/Private/MuJoCo/Core/Spec/MjSpecWrapper.cpp`（`FMujocoSpecWrapper::PrepareMeshForMuJoCo`）

```diff
     UStaticMesh* Mesh = SMC->GetStaticMesh();
-    UBodySetup* BodySetup = nullptr; // Mesh->GetBodySetup();
-    // if (!BodySetup || BodySetup->TriMeshGeometries.Num() == 0) return ResultNames;
-    if (!BodySetup) return ResultNames;
 
     // 三角形数据在下方通过 UStaticMesh::GetPhysicsTriMeshData() 提取，
     // 不再依赖 UBodySetup 的物理后端相关成员（UE4.26/PhysX 没有 TriMeshGeometries）。
     FString MeshType = bComplexMeshRequired ? "Complex" : "Simple";
```

即只保留 `UStaticMesh* Mesh = SMC->GetStaticMesh();`，让下面的导出路径可达。

### 4.2 `GetPhysicsTriMeshData` 这一段在做什么

修复后的导出路径里有一段关键检查（`MjSpecWrapper.cpp:274` 起）：

```cpp
FTriMeshCollisionData CollisionData;
if (!Mesh->GetPhysicsTriMeshData(&CollisionData, /*bInUseAllTriData=*/true) ||
    CollisionData.Vertices.Num() == 0 || CollisionData.Indices.Num() == 0)
{
    UE_LOG(LogURLabWrapper, Warning,
        TEXT("PrepareMeshForMuJoCo: '%s' has no triangle data (no render LOD or collision sections)."), *AssetName);
    return ResultNames;
}
```

作用：从 `UStaticMesh` 资产里取出**顶点 + 面索引**，供后面写成 OBJ、注册成 MuJoCo 的 `<mesh>` 资产。

| 条件 | 含义 |
| --- | --- |
| 接口返回 `false` | 拿不到三角形数据 |
| `Vertices.Num() == 0` | 没有顶点 |
| `Indices.Num() == 0` | 没有面 |

- `bInUseAllTriData = true`：使用 LOD0 的全部三角形（不按碰撞设置筛选）；UE4.26 在没有编辑器数据时也会强制等价于 true。
- 失败后日志会出现 `has no triangle data ...`，此时应检查对应的 `UStaticMesh` 资产（重新导入、确认有渲染 LOD/CPU Access），而不是继续查控制器或物理代码。

成功后紧接着：顶点转换（UE 厘米 → 米、Y 取反、索引反转）→ 写 `Simple_<AssetName>.obj` → `AddMeshAsset`（定义在 `MjSpecWrapper.cpp:96`，调用在 `:301`）→ `mjs_addMesh` + `mj_addFileVFS`。

---

## 总结

逻辑上导入成功，但真正生成 mjModel 时用到的网格资产从来没被注册。原因就是 `PrepareMeshForMuJoCo` 里的 `BodySetup = nullptr; if (!BodySetup) return;`——编译期恒真，整个网格导出函数被优化为空，`mjs_addMesh` 一次都没调用；`mj_compile` 检查 geom 的 meshname 时自然找不到。删掉这三行旧守卫并重新编译，这类含 mesh 的模型即可正常编译。
