# 02 ROS 2 Control 控制架构

本文行数：381行，预期阅读时长：18分钟

<a id="developer-overview"></a>

## JTC 算出了 0.010 rad，接下来谁把它发给机械臂？

沿用[上一章](../01_execution_overview/README.md)的单关节例子。轨迹开始后 20 ms，关节轨迹控制器（Joint Trajectory Controller，简称 JTC）算出目标角为 0.010 rad。假如现在把 i10 换成一台只在电脑里运行的假机械臂，JTC 还需要调用遨博的 `servoJoint` 吗？

**两种情况下，JTC 做的都是把 0.010 rad 写入关节的位置命令接口。** 在 i10 上，硬件插件取出这个数，和其余五个关节的目标一起交给厂商 SDK。在假机械臂上，另一套插件可以直接用这个数更新模拟的关节位置。JTC 只需要知道自己能读写哪些关节量。

`ros2_control` 是 ROS 2 的机器人控制框架。它把控制算法和设备读写分开，给两边约定了交换数据的接口，还负责加载插件、分配接口、组织每一轮控制。对开发者来说，换设备时可以保留轨迹控制算法，换控制算法时也可以复用设备驱动。前提是双方对关节名称、接口类型和数值含义的约定都能对上。

## 1. ros2_control 里面有什么？

上一章的图跟着**一条命令**走。这次换个角度，看看程序运行起来后，**谁在调用谁**。图中所有组件都在 i10 的上位机上，真正的控制柜在图外。

```mermaid
%%{init: {"theme": "base", "themeVariables": {"fontFamily": "Arial, sans-serif", "primaryColor": "#eef2ff", "primaryTextColor": "#172033", "primaryBorderColor": "#5367b8", "lineColor": "#53617a", "secondaryColor": "#f7f9fc", "tertiaryColor": "#ffffff", "clusterBkg": "#f7f9fc", "clusterBorder": "#8794b8", "edgeLabelBackground": "#ffffff"}}}%%
flowchart TB
    subgraph FRAME["上位机上的 ros2_control"]
        direction TB
        CM["Controller Manager<br/>控制器管理器"]
        JTC["轨迹控制器 JTC<br/>计算各关节的目标角"]
        JSB["关节状态广播器<br/>发布关节状态"]
        RM["Resource Manager<br/>资源管理器"]
        HW["i10 硬件插件<br/>读反馈、发命令"]
        CM -->|调度| JTC
        CM -->|调度| JSB
        CM -->|委托硬件读写| RM
        RM -->|加载和调用| HW
    end
    style FRAME fill:#f7f9fc,stroke:#8794b8,color:#172033
    classDef component fill:#eef2ff,stroke:#5367b8,color:#172033,stroke-width:1px
    class CM,JTC,JSB,RM,HW component
```

先看最上面的 **Controller Manager（控制器管理器，CM）**。在这套 i10 项目中，`steady_control_node` 按周期调用 CM。CM 负责加载和管理控制器，知道哪些控制器已经激活、各自需要什么接口，也组织每一轮的读、算、写。

- 左边的 **JTC** 是一个控制器插件。执行程序通过 [ROS 2 Action](../../ros2/01_nodes_interfaces/README.md) 把整条轨迹交给它。每次轮到它更新时，它根据轨迹时间算出当前目标，读取关节状态并检查误差。
- 中间的 **Joint State Broadcaster（关节状态广播器，JSB）** 负责把关节状态发布给其他 ROS 2 节点。CM 调度它时，它从 i10 的状态接口读取各关节的实际角度和角速度，按关节名把这些值组织成 `sensor_msgs/msg/JointState` 消息，发布到 `/joint_states` 话题。JSB 不向关节写入控制命令。
- 右边的 **Resource Manager（资源管理器，RM）** 负责加载硬件组件、管理它们的接口，并在读写时调用硬件插件。i10 硬件插件实现了框架规定的硬件接口（Hardware Interface），具体怎样从设备取数、怎样调用 `servoJoint`，都写在插件里。一个系统级插件可以封装整台机械臂；传感器或独立电机也可以使用各自类型的硬件组件。

**JTC 和 JSB 都直接读取同一份关节反馈。** JTC 用它检查轨迹跟踪误差，无需订阅 `/joint_states`。如果你想用一个独立的 Python 节点记录示教时的关节运动，就可以订阅 JSB 发布的 `/joint_states`，按关节名找到第六轴，逐帧记录角度。

图里 JTC 和硬件插件之间没有调用箭头。JTC 怎样一边读取反馈，一边把目标交给硬件插件？

<a id="interfaces"></a>

## 2. 为什么同一个关节有两个 position？

假设轨迹开始后 20 ms，i10 第六轴 `wrist3_joint` 的反馈是 0.009 rad，JTC 算出的目标是 0.010 rad。JTC 写入目标后，关节状态广播器马上去读这个关节，会读到多少？

**仍然是 0.009 rad。** 同一个关节有两个 `position`，一个记录“实际转到了哪里”，另一个记录“这一刻应该转到哪里”。写入目标不会覆盖反馈。

### 在哪里配置 JTC 读什么、写什么？

i10 工程的 `src/cap_arm_execution/config/controllers.yaml` 里，`/right_arm/arm_controller` 是右臂的 JTC 实例。下面摘出它申请关节接口用的三个参数。

```yaml
/right_arm/arm_controller:
  ros__parameters:
    joints: [shoulder_joint, upperArm_joint, foreArm_joint,
             wrist1_joint, wrist2_joint, wrist3_joint]
    command_interfaces: [position]
    state_interfaces: [position, velocity]
```

从 JTC 的角度读这段配置。`joints` 列出它控制的六个关节，下面两行对每个关节都生效。

- `command_interfaces: [position]` 指定 JTC **写什么**。每个关节只写一个目标角度（rad）。这就是下文所说的“只写 `position`”。
- `state_interfaces: [position, velocity]` 指定 JTC **读什么**。每个关节都读实际角度（rad）和实际角速度（rad/s）。这里有 `velocity`，所以 JTC 能读到角速度，但它没有申请写入目标角速度的接口。

把第六轴的关节名和物理量用 `/` 拼起来，就能看出为什么只看接口名还分不清目标和反馈。

| 接口类别 | 接口名 | 本轮示例值 | 数据流向 |
| --- | --- | ---: | --- |
| 状态接口 `state` | `wrist3_joint/position` | 0.009 rad | 硬件插件 → JTC 和关节状态广播器 |
| 命令接口 `command` | `wrist3_joint/position` | 0.010 rad | JTC → 硬件插件 |

### 同名的两个接口怎样分开存值？

YAML 声明 JTC 需要哪些接口，硬件插件负责提供对应的读写入口。这里的接口直接访问上位机进程内的数据，无需经过 ROS 话题。看 i10 硬件插件导出接口的两行 C++，关键在最后一个参数。

```cpp
// export_state_interfaces() 里，提供实际角度
out.emplace_back(info_.joints[i].name, "position", &positions_[i]);

// export_command_interfaces() 里，提供目标角度的存储位置
out.emplace_back(info_.joints[i].name, "position", &commands_[i]);
```

第六轴对应数组下标 `i = 5`。两个接口分别指向 `positions_[5]` 和 `commands_[5]`。激活控制器时，CM 从 RM 取得对应的访问句柄，再交给 JTC。可以把句柄理解成带有读写权限的引用。

JTC 和广播器可以通过各自的状态句柄读同一个 `positions_[5]`。而 `commands_[5]` 对应的命令接口，同一时刻只能由一个控制器占用。JTC 通过命令句柄写入 0.010 rad 时，更新的只有上位机内存里的目标角。接下来，RM 调用硬件插件的 `write()`，插件才把目标发给控制柜。

<a id="cycle"></a>

## 3. 一轮控制里，先读到什么，后写出什么？

i10 项目的 `steady_control_node.cpp` 创建了控制器管理器 `cm`，并在控制线程里反复执行下面三行。

```cpp
cm->read(execution_time, elapsed);
cm->update(execution_time, elapsed);
cm->write(execution_time, elapsed);
```

`execution_time` 是本轮采用的[执行时刻](../03_time_and_clocks/README.md#execution-clock)，`elapsed` 是本轮与上轮开始之间实际经过的时间。项目用主机单调时钟计算间隔。配置的更新频率是 50 Hz，名义周期为 20 ms。为了便于计算，下面假设本轮恰好对应轨迹开始后的 20 ms，执行许可有效，伺服已就绪，轨迹仍在容差内。

| 顺序 | 谁在执行 | 只看第六轴会看到什么 |
| --- | --- | --- |
| ① `read()` | CM → RM → i10 硬件插件 | 插件从最新一帧反馈缓存中取出 0.009 rad，更新 `positions_[5]` |
| ② `update()` | CM → JTC | JTC 读到 0.009 rad，按时间插值得到 0.010 rad，算出误差 0.001 rad，把 0.010 rad 写入 `commands_[5]` |
| ③ `write()` | CM → RM → i10 硬件插件 | 插件检查许可、故障和伺服状态，通过 SDK 的 `servoJoint` 发送整组六轴目标，第六个数为 0.010 rad |

<a id="rtde"></a>

### 反馈缓存里的 0.009 rad 从哪里来？

i10 硬件插件通过 **RTDE（Real-Time Data Exchange，实时数据交换）** 向控制柜订阅六轴状态。每收到一帧，SDK 就调用插件注册的回调函数，更新反馈缓存。轮到 `read()` 时，插件直接把最新角度和角速度复制到状态接口，省去了每轮向控制柜查询再等待回答的过程。

插件还通过 **RPC（Remote Procedure Call，远程过程调用）** 调用控制柜的函数。一次 RPC 查询得到一次回答，RTDE 订阅成功后会持续收到数据。这个项目用 RTDE 收反馈，用 RPC 调用 `servoJoint` 发目标。遨博的 RTDE 本身也支持写入数据。参见[遨博 SDK 功能模块](https://docs.aubo-robotics.cn/aubo_sdk_docs/guide_sdk/2_sdk_function_module.html)和[RTDE 协议说明](https://docs.aubo-robotics.cn/aubo_sdk_docs/guide_sdk/3_protocol/2_rtde_protocol.html)。

<details>
<summary>对照 i10 源码，从订阅字段追到 positions_[5]</summary>

在 i10 工程的 `tools/aubo_driver_vendor/aubo_ros2_driver/src/aubo_hardware_interface.cpp` 中，先找 `setTopic`。下面只调整了排版。

```cpp
const int topic = rtde_->setTopic(
    false,
    {"R1_actual_q", "R1_actual_qd", "R1_robot_mode", "R1_safety_mode", "R1_target_q"},
    100, 0);
```

`false` 表示从控制柜订阅，`100` 是请求频率（Hz），`0` 是 RTDE 通道号。这里的 `topic` 由厂商 SDK 管理，与 ROS 2 话题分属两套通信机制。

| [遨博 RTDE 字段](https://docs.aubo-robotics.cn/aubo_sdk_docs/guide_sdk/9_appendix/2_rtde_recipe.html) | 这一帧里有什么 |
| --- | --- |
| `R1_actual_q`、`R1_actual_qd` | 六轴实际角度（rad）和角速度（rad/s），各 6 个数 |
| `R1_robot_mode`、`R1_safety_mode` | 机器人运行模式和安全模式 |
| `R1_target_q` | 控制柜报告的六轴目标角（rad）。它与上位机 JTC 本轮刚算出的目标可能对应不同时刻 |

`subscribe` 注册的回调按上述顺序解析数据。沿第六轴看，实际角度由 `R1_actual_q` 的第六个元素经 `feedback_.accept(...)` 存入 `feedback_.q[5]`。回调更新缓存和控制线程复制缓存时用同一把锁，避免读到两帧拼在一起的位置和速度。

```cpp
// read() 中已有反馈帧时的数据复制部分，省略加锁和有效性检查
positions_ = feedback_.q;
velocities_ = feedback_.qd;
```

复制后，JTC 就能通过第六轴的位置状态接口读到 `positions_[5]`。后续回调即使更新了 `feedback_.q[5]`，也要等下一次 `read()` 才会影响这个状态接口。

</details>

<a id="feedback-rates"></a>

i10 驱动按 100 Hz 请求反馈，控制线程按 50 Hz 取最新值。两者独立运行，`read()` 无需等满两帧。见[第 03 章的逐帧时间表](../03_time_and_clocks/README.md#feedback-rates)。

### RTDE 和 JSB 都传递关节状态，各自传给谁？

沿着 20 ms 这一轮的第六轴反馈，可以看到同一个数经过了两段通信，中间由硬件插件的 `read()` 衔接。

```text
i10 控制柜 ──RTDE──→ 插件缓存 0.009 rad
                         │ read()
                         ↓
                  位置状态接口 0.009 rad
                     ├──→ JTC 用来检查跟踪误差
                     └──→ JSB ──/joint_states──→ ROS 2 数据采集节点
```

CM 在同一轮 `update()` 中调度 JTC 和 JSB。即使 JTC 已写入 0.010 rad 的目标，JSB 从状态接口读到的仍是 **0.009 rad**。

### 20 ms 落后了 0.001 rad，40 ms 怎么办？

沿用上一章的线性轨迹。只要继续正常执行，40 ms 的目标角就是 0.020 rad。在这套只写 `position` 的配置中，JTC 直接写入插值结果。它会检查跟踪误差，但不会把上一轮的 0.001 rad 再加到目标上。关节伺服系统会根据收到的目标和自身反馈调节电机，具体算法和频率要查设备资料。

现在假设 40 ms 这一轮读到的角度是 0.0195 rad。下面两个减法回答了不同的问题。

| 要问的问题 | 计算 | 结果 |
| --- | --- | ---: |
| 从 20 ms 读到的位置出发，到 40 ms 的目标总共需要转多少？ | 0.020 − 0.009 | 0.011 rad |
| 到了 40 ms 这一轮，还差多少？ | 0.020 − 0.0195 | 0.0005 rad |

第二行才是 JTC 本轮算出的跟踪误差。两次反馈都是假设值，不能据此推断误差会逐轮减半，或实际角度总会落后于目标。

<a id="vendor-feedback"></a>

### 换一台机械臂，还要用 RTDE 吗？

**RTDE 这个名字有多家厂商使用。** 许多机械臂都能向上位机反馈关节状态，具体开放哪些数据、能否连续订阅、用什么协议，要看型号和控制柜提供的接口。以读取实际角度和角速度为例。

| 设备 | 上位机怎样取反馈 | 实际角度（rad） | 实际角速度（rad/s） |
| --- | --- | --- | --- |
| 遨博 i10 | 通过 [AUBO SDK](https://docs.aubo-robotics.cn/aubo_sdk_docs/guide_sdk/3_protocol/2_rtde_protocol.html) 订阅 RTDE 字段 | `R1_actual_q` | `R1_actual_qd` |
| 优傲 UR | 按 [UR RTDE 协议](https://docs.universal-robots.com/tutorials/communication-protocol-tutorials/rtde-guide.html) 配置输出字段 | `actual_q` | `actual_qd` |
| Franka FR3 | 通过 [FCI（Franka Control Interface）](https://frankarobotics.github.io/docs/overview.html) 读取 [RobotState](https://frankarobotics.github.io/libfranka/pylibfranka/latest/api/state.html) | `state.q` | `state.dq` |

遨博和优傲都叫 RTDE，但订阅步骤和数据包格式不同，客户端不能直接互换。换成 Franka 时，连通信接口的名称也变了。**对 JTC 来说，共同点在硬件插件提供的关节接口。** 各插件把反馈按关节名映射到 `position` 和 `velocity` 状态接口。只要命令接口也满足要求，按新机械臂配置好关节名、顺序和单位，就可以复用 JTC 的轨迹算法。

厂商通信的细节见[第 06 章的 RTDE 数据包对照](../06_industrial_communication/README.md#protocol)。接下来再换一种情况，看看没有控制柜和网络反馈的 Panda 假硬件怎样提供同样的接口。

<a id="panda"></a>

## 4. 换成 Panda，怎样从配置找到这几个组件？

仓库里的 Panda 有七个手臂关节，使用假硬件 `mock_components/GenericSystem`。先看第一轴 `panda_joint1`，依次查清三个问题。

### 硬件能提供什么？

[机器人描述](../../manipulation/packages/panda_moveit_config/config/panda.urdf.xacro)调用了 [panda.ros2_control.xacro](../../manipulation/packages/panda_moveit_config/config/panda.ros2_control.xacro) 中的宏。Xacro 展开后，URDF 里会有下面这段硬件声明。为便于阅读，只保留第一轴。

```xml
<ros2_control name="FakeSystem" type="system">
  <hardware>
    <plugin>mock_components/GenericSystem</plugin>
  </hardware>
  <joint name="panda_joint1">
    <command_interface name="position"/>
    <state_interface name="position">
      <param name="initial_value">0</param>
    </state_interface>
    <state_interface name="velocity"/>
  </joint>
</ros2_control>
```

`FakeSystem` 是这套硬件组件的实例名，`plugin` 指定 RM 要加载的实现。第一轴能写位置、读位置和速度，初始位置 0 rad 来自 [initial_positions.yaml](../../manipulation/packages/panda_moveit_config/config/initial_positions.yaml)。

### 控制器需要什么？

[ros2_controllers.yaml](../../manipulation/packages/panda_moveit_config/config/ros2_controllers.yaml) 里有两处 `panda_arm_controller`。下面把列表改成单行，省略夹爪和广播器。

```yaml
controller_manager:
  ros__parameters:
    update_rate: 100
    panda_arm_controller:
      type: joint_trajectory_controller/JointTrajectoryController

panda_arm_controller:
  ros__parameters:
    joints: [panda_joint1, panda_joint2, panda_joint3, panda_joint4,
             panda_joint5, panda_joint6, panda_joint7]
    command_interfaces: [position]
    state_interfaces: [position, velocity]
```

第一处把实例名 `panda_arm_controller` 对应到 JTC 插件类型。第二处告诉这个实例要控制哪些关节、读写哪些量。把每个关节名和接口名组合起来，就得到 **7 个命令接口**和 **14 个状态接口**。七个角度的单位是 rad，七个角速度的单位是 rad/s。夹爪有自己的控制器，另算。

对照上面的 XML，`velocity` 只出现在状态接口中。如果在 YAML 里把命令改成 `velocity`，JTC 就会请求 `panda_joint1/velocity` 等速度**命令**接口。硬件只提供同名的速度**状态**接口，激活时就无法分配所需的写入权。

### 谁来提交轨迹？

[moveit_controllers.yaml](../../manipulation/packages/panda_moveit_config/config/moveit_controllers.yaml) 告诉 MoveIt 哪些关节由哪个 Action 服务端接收。把控制器名 `panda_arm_controller` 和 `action_ns: follow_joint_trajectory` 拼起来，在本例的根命名空间下就是 `/panda_arm_controller/follow_joint_trajectory`。

一个简单的排错办法是看改动发生在哪一层。MoveIt 发错了地址，查 Action 映射。JTC 请求了错误的接口，查控制器 YAML。想知道为什么没有速度命令接口，查 URDF 和硬件插件。三份文件的完整对照见 [MoveIt 配置](../../manipulation/02_moveit_setup/README.md)。

<a id="activation"></a>

## 5. 配置写好了，JTC 就在工作了吗？

Panda 的 [demo.launch.py](../../manipulation/packages/panda_moveit_config/launch/demo.launch.py) 调用 MoveIt 的启动辅助函数。它会启动包含 CM 的 `ros2_control_node`，再通过 [spawn_controllers.launch.py](../../manipulation/packages/panda_moveit_config/launch/spawn_controllers.launch.py) 启动 `spawner`。这个工具向 CM 请求加载、配置和激活控制器。

| 操作 | 成功后的控制器状态 | 此时发生了什么 |
| --- | --- | --- |
| 加载 | `unconfigured` | CM 根据插件类型创建了控制器实例 |
| 配置 | `inactive` | JTC 已读取参数，知道自己需要哪些接口，尚未取得命令接口 |
| 激活 | `active` | CM 分配接口并激活 JTC，控制循环开始调度它 |

这里有一个容易误判的现象。**能看到 `/joint_states` 持续更新时，JTC 仍然可能是 `inactive`。** 只要硬件在更新状态，广播器已经激活，它就可以独立发布关节状态。

### 在 Panda 假硬件上看一次激活前后

下面是一次本机 ROS 2 Humble 验证。使用上面的机器人描述和控制器 YAML，单独启动控制器管理器、广播器和手臂 JTC。为了观察中间状态，先让广播器运行，让 JTC 停在 `inactive`，然后再激活 JTC。全程没有启动夹爪控制器。

| 检查项 | 激活手臂 JTC 前 | 激活手臂 JTC 后 |
| --- | --- | --- |
| 硬件组件 `FakeSystem` | `active` | `active` |
| `joint_state_broadcaster` | `active` | `active` |
| `panda_arm_controller` | `inactive` | `active` |
| 第一轴位置命令接口 | `[available] [unclaimed]` | `[available] [claimed]` |
| 手臂 JTC 持有的命令接口数 | 0 | 7 |
| 夹爪位置命令接口 | `[available] [unclaimed]` | `[available] [unclaimed]` |

`available` 表示硬件已让这个接口可用，`claimed` 表示已有控制器取得了它的写入权。两者可以同时出现。要知道占用者是谁，去控制器列表中看哪一个实例的 `claimed interfaces` 包含这个名字。即使 JTC 已经激活，也可能还在等第一条轨迹。

<details>
<summary>按需查阅 · 已有运行中的系统时，怎样查这张表？</summary>

在已加载 ROS 2 Humble 环境、与目标节点处于同一 ROS 域的终端中，下面三条命令只查询状态。这里使用 Panda 的管理器名称。

```bash
ros2 control list_hardware_components -c /controller_manager
ros2 control list_hardware_interfaces -c /controller_manager
ros2 control list_controllers -c /controller_manager --verbose
```

第一条看硬件插件和生命周期，第二条分开列出命令接口和状态接口，第三条把控制器需要的接口（`required`）与实际持有的命令接口（`claimed`）列在一起。若连管理器服务都找不到，先核对命名空间。i10 项目的右臂管理器名为 `/right_arm/controller_manager`。

</details>

<a id="mock-feedback"></a>

## 6. 假硬件没有电机，为什么也有跟踪误差？

沿用刚才的 Panda 配置，直接向手臂 JTC 发送一次 `FollowJointTrajectory` 目标。按 `panda_joint1` 到 `panda_joint7` 排列，七轴从 0 rad 开始。第一轴在 100 ms 到达 0.050 rad，另外六轴保持 0 rad。两个路点只给位置，JTC 在两点间做线性插值。这是用来检查数据传递的假硬件输入。

Panda 控制器管理器的更新频率配置为 100 Hz，名义周期 10 ms。这不代表 Action 客户端每 10 ms 都会收到一条反馈。下面取自这次运行收到的两条 Action 反馈，时间取各自的 `desired.time_from_start`，即 JTC 计算该反馈时相对轨迹起点的时间。每行的两个角度都来自同一条消息的第一轴。

| 轨迹时间 | 期望角 `desired` | 反馈角 `actual` | 期望减反馈 |
| ---: | ---: | ---: | ---: |
| 40.022 ms | 0.020011 rad | 0.015034 rad | 0.004977 rad |
| 90.199 ms | 0.045099 rad | 0.039997 rad | 0.005102 rad |

先看第一行。0.050 rad 分 100 ms 走完，每 10 ms 大约走 0.005 rad。期望角和反馈角的差是 0.004977 rad，接近**一个控制周期的位移**。这是本次假硬件运行记录到的现象。回到 `read → update → write` 的顺序，就能解释这个现象。

1. 本轮 `read()` 时，默认配置下的 `GenericSystem` 把上轮的位置命令复制到位置状态。第一轴读到约 0.015034 rad。
2. 随后 JTC 在 `update()` 里算出本轮目标约 0.020011 rad。它把新目标和刚才读到的状态一起填进 Action 反馈。
3. 下一轮 `read()` 才会把 0.020011 rad 读作状态。这次运行的 `/joint_states` 中也依次出现了 0.015034 和 0.020011 rad。

最后 Action 返回成功（`status = 4`，即 `SUCCEEDED`；`error_code = 0`），第一轴状态稳定在 0.050 rad。这个例子里，先读旧状态、再算新命令，就足以产生运动中的差值。判断真机是否存在额外滞后，还要看设备反馈的采样时刻、传输和执行过程。

<a id="feedback"></a>

## 7. 查看反馈时，应该看哪个接口？

同一帧设备状态可能出现在好几处。排查问题时，先确定要看的是谁读到的值。

| 关注的问题 | 看哪里 | 数据怎样到达这里 |
| --- | --- | --- |
| 这一轮 JTC 用了什么关节角？ | 位置状态接口 | RTDE 回调更新插件缓存，`read()` 把缓存复制到状态接口 |
| ROS 节点能看到哪些关节状态？ | `/joint_states` | 广播器读取状态接口并发布 |
| 这条轨迹跟得怎么样？ | `FollowJointTrajectory` 的反馈 | JTC 把同一轮的 `desired`、`actual` 和 `error` 交给 Action 客户端 |
| 右臂执行程序还有新鲜的设备状态吗？ | `/right_arm/hardware_status` | i10 插件在 RTDE 回调中另外发布，执行程序独立接收、校验和采纳 |

最后一行是 i10 项目专门增加的监视途径。它直接从 RTDE 回调发出，绕过了 JSB。看到 `/joint_states` 正常更新，仍需单独检查执行程序有没有收到并采纳 `hardware_status`。

**第 03 章时间问题索引**　[谁按周期执行，谁收到消息才处理？](../03_time_and_clocks/README.md#triggers) · [一帧晚到 2 ms，误差会变多少？](../03_time_and_clocks/README.md#feedback-rates) · [驱动一直在发布，为什么执行端仍会超时？](../03_time_and_clocks/README.md#freshness)

<details>
<summary>沿 Humble 源码核对一次从接收轨迹到写入关节的过程</summary>

本机验证使用 ROS 2 Humble，`controller_manager`、`hardware_interface`、`joint_state_broadcaster` 为 2.53.1，`joint_trajectory_controller` 为 2.52.1。下面的链接固定到对应版本。

| 从哪里开始 | 阅读时追踪的值 |
| --- | --- |
| [CM 激活控制器](https://github.com/ros-controls/ros2_control/blob/2.53.1/controller_manager/src/controller_manager.cpp#L1577-L1686) | `claim_command_interface` 和 `claim_state_interface` 得到两组句柄，`assign_interfaces` 交给控制器 |
| [RM 分配命令接口](https://github.com/ros-controls/ros2_control/blob/2.53.1/hardware_interface/src/resource_manager.cpp#L907-L933) | 先查可用性，再查是否已被占用，返回的句柄释放时归还写入权 |
| [JTC 接受目标](https://github.com/ros-controls/ros2_controllers/blob/2.52.1/joint_trajectory_controller/src/joint_trajectory_controller.cpp#L1297-L1316) | `goal_accepted_callback` 取出整条轨迹，交给 `add_new_trajectory_msg`，供周期更新读取 |
| [CM 周期调用](https://github.com/ros-controls/ros2_control/blob/2.53.1/controller_manager/src/controller_manager.cpp#L2173-L2236) | `read` 与 `write` 转交 RM，`update` 调用本轮应更新的活动控制器 |
| [JTC 计算与写入](https://github.com/ros-controls/ros2_controllers/blob/2.52.1/joint_trajectory_controller/src/joint_trajectory_controller.cpp#L184-L346) | 依次找 `read_state_from_state_interfaces`、`sample`、`assign_interface_from_point` 和 `setFeedback` |
| [广播器发布状态](https://github.com/ros-controls/ros2_controllers/blob/2.53.1/joint_state_broadcaster/src/joint_state_broadcaster.cpp#L351-L406) | 从 `state_interfaces_` 读值，按关节名组织消息 |
| [假硬件更新位置](https://github.com/ros-controls/ros2_control/blob/2.53.1/hardware_interface/src/mock_components/generic_system.cpp#L599-L612) | 在 `GenericSystem::read` 里找位置命令赋给位置状态的语句 |

</details>

<details>
<summary>在 i10 工程里找到同一组接口和监视记录</summary>

下面的路径相对于外部工程 `i10_rh56_refueling_ws/`。代码说明当前实现，历史试验的观察以[案例索引](../cases/aubo_i10/README.md)为准。

| 文件 | 从哪里读起 |
| --- | --- |
| `src/cap_arm_execution/launch/right_arm.launch.py` | `steady_control_node` 在 `right_arm` 命名空间启动，`spawner` 请求加载广播器和 `arm_controller` |
| `src/cap_arm_execution/config/controllers.yaml` | `update_rate: 50`、六个关节名、`command_interfaces` 和 `state_interfaces` |
| `src/cap_arm_execution/src/steady_control_node.cpp` | `control_thread` 中的 `cm->read`、`cm->update`、`cm->write` |
| `tools/aubo_driver_vendor/aubo_ros2_driver/src/aubo_hardware_interface.cpp` | 从 `export_state_interfaces` 和 `export_command_interfaces` 追到 `read`、`write`，另看 RTDE 回调中的 `publisher_->publish` |
| `tools/arm_execution_worker.py` | 区分 Action 的 `feedback` 与状态订阅的 `FeedbackTrace.arrival`、`FeedbackTrace.decision` |
| `src/fuel_cap_task/arm_execution_monitor.py` | `ExecutionMonitor.receive` 判断序号和时效，`fresh` 检查最后采纳的帧 |

</details>

**复习时沿着一个关节读。** 先在硬件描述里找它能提供的接口，再去控制器配置里找谁要用这些接口。运行时查谁拿到了写入权，最后用同一轮的期望和反馈判断跟踪情况。

Humble 官方资料包括[框架架构](https://control.ros.org/humble/doc/getting_started/getting_started.html)、[控制器管理器](https://control.ros.org/humble/doc/ros2_control/controller_manager/doc/userdoc.html)、[JTC 的接口与 Action](https://control.ros.org/humble/doc/ros2_controllers/joint_trajectory_controller/doc/userdoc.html)、[关节状态广播器](https://control.ros.org/humble/doc/ros2_controllers/joint_state_broadcaster/doc/userdoc.html)和[假硬件](https://control.ros.org/humble/doc/ros2_control/hardware_interface/doc/mock_components_userdoc.html)。

[上一章 · 机械臂运动执行全貌](../01_execution_overview/README.md) · [专题目录](../README.md) · [下一章 · 时间系统与时钟同步](../03_time_and_clocks/README.md)
