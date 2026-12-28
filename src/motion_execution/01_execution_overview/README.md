# 01 机械臂运动执行全貌

本文行数：257行，预期阅读时长：16分钟

<a id="developer-overview"></a>

## 我只发了一次请求，后面是谁一直在发指令？

一次 i10 右臂净空试验中，上层程序提交了包含 **42 个路点**的轨迹。轨迹时长约 **18.23 秒**，控制器按 **50 Hz** 更新。若每个控制周期只取一个路点，42 个点不到一秒就会用完。那之后的十几秒，机械臂依据什么运动？

**上层交给控制器的是一张带时间的目标表。控制器反复看表，算出此刻该到哪里。上位机上的硬件驱动程序把目标发给控制柜，控制柜传回的关节反馈告诉我们实际到了哪里。**

可以把它想成坐高铁。时刻表列出几个站的到达时间，列车仍要在站与站之间持续运行和控制。机械臂也类似：路点规定若干时刻的目标，插值补出中间时刻的目标，伺服系统再让关节跟随。

### i10 总体物理架构

沿实线看目标怎样变成关节运动，沿虚线看实际位置怎样传回上位机。图中只画出一个关节，六个关节共用上位机与控制柜之间的网络连接。

- 蓝色：上位机、轨迹控制器、硬件驱动程序。
- 黄色：机械臂控制柜。
- 绿色：伺服驱动器、电机、编码器。

```mermaid
%%{init: {"theme": "base", "themeVariables": {"fontFamily": "Arial, sans-serif", "primaryColor": "#eef2ff", "primaryTextColor": "#172033", "primaryBorderColor": "#5367b8", "textColor": "#172033", "lineColor": "#64748b", "secondaryColor": "#f7f9fc", "tertiaryColor": "#ffffff", "clusterBkg": "#f7f9fc", "clusterBorder": "#8794b8", "edgeLabelBackground": "#ffffff"}}}%%
flowchart TB
    subgraph PC["上位机 · 运行 ROS 2 的电脑"]
        APP["ros2_control<br/>轨迹控制器 JTC"]
        DRIVER["硬件驱动程序 · i10 硬件插件<br/>通过厂商 SDK 收发数据"]
        APP -->|本周期的六轴目标角| DRIVER
        DRIVER -.->|关节状态接口| APP
    end
    CTRL["i10 控制柜 · 厂商控制软件<br/>接收目标，汇总关节状态"]
    subgraph AXIS["关节执行系统"]
        DRIVE["伺服驱动器<br/>调节电机电流"]
        MOTOR["电机带动关节转动"]
        SENSOR["编码器测量位置"]
        DRIVE -->|电流| MOTOR
        MOTOR -.-> SENSOR
        SENSOR -.->|位置反馈| DRIVE
    end
    DRIVER -->|网线 · RPC 调用 servoJoint| CTRL
    CTRL -.->|网线 · RTDE 反馈帧| DRIVER
    CTRL -->|伺服指令| DRIVE
    DRIVE -.->|关节状态| CTRL
    style PC fill:#f7f9fc,stroke:#8794b8,color:#172033
    style AXIS fill:#f7f9fc,stroke:#8794b8,color:#172033
    classDef component fill:#eef2ff,stroke:#5367b8,color:#172033
    classDef actuator fill:#e1f5ef,stroke:#277965,color:#133d35
    class APP,DRIVER component
    style CTRL fill:#fff3d8,stroke:#ab7324,color:#513711
    class DRIVE,MOTOR,SENSOR actuator
    linkStyle default stroke-width:2px
```

- **硬件驱动程序**是上位机上的 C++ 软件。后文说的“驱动收到一帧反馈”，就是控制柜发出一帧 RTDE 数据，i10 硬件插件通过 SDK 收到它并[更新反馈缓存](../02_ros2_control/README.md#rtde)。控制循环会读到哪一帧，见[100 Hz 反馈与 50 Hz 控制循环](../03_time_and_clocks/README.md#feedback-rates)。
- **伺服驱动器**是给电机供电并调节电流的电子设备。图中按功能把它和电机、编码器画在一起，具体装在控制柜里还是关节内，要看对应机型的硬件设计。

[打开 i10 真机日志回放](execution_lab.html) · [查看原始记录出处](../cases/aubo_i10/README.md#clearance)

> 先看全段的第六轴，再切到启动对照。前者用秒，后者用毫秒。两组都是过去的记录，页面可直接离线打开。

## 1. 先用两个路点算一遍

先看一个转动关节的简化例子。为了演示插值，**我们人为设定**一条只有起点和终点的轨迹：起点在轨迹开始时刻（0 ms），角度为 0 rad；终点由轨迹制作者设在 100 ms，角度为 0.05 rad。100 ms 是这条示例轨迹的设定时长，不是由 50 Hz 推出来的。零位记为 0 rad，正方向由关节轴定义。假设控制器仍按 50 Hz 更新，也就是每 20 ms 采样一次，并在两点之间做线性插值，暂不考虑周期抖动。

| 相对轨迹起点的时间 | 此刻期望角度 | 这个数从哪里来 |
| ---: | ---: | --- |
| 0 ms | 0.000 rad | 起点 |
| 20 ms | 0.010 rad | 走过总时间的 1/5 |
| 40 ms | 0.020 rad | 走过总时间的 2/5 |
| 60 ms | 0.030 rad | 走过总时间的 3/5 |
| 80 ms | 0.040 rad | 走过总时间的 4/5 |
| 100 ms | 0.050 rad | 终点 |

因此，这两个路点分别是（0 ms，0 rad）和（100 ms，0.05 rad）。控制周期为 20 ms，所以控制器会在 0、20、40、60、80、100 ms 这些时刻计算目标；中间四个目标由插值得到。轨迹只有两个路点，但两点之间有五个时间间隔，也就有六个采样时刻。假设 40 ms 时测得关节角为 0.018 rad，那么跟踪误差按“期望角减实际角”计算，结果是 **0.002 rad**。若改用终点 0.050 rad 相减，得到的 0.032 rad 表示当前角度与终点的距离，不是这一时刻的跟踪误差。

### 这些中间目标由谁算，误差由谁补

前面的高铁比喻里，时刻表可以看作上层轨迹，司机需要根据时刻表知道列车此刻应该到哪里。放到这套机械臂系统中，这个“司机”并不是一个单独的组件，而是分成了两层职责。

| 高铁比喻 | 机械臂中的对应部分 | 负责什么 |
| --- | --- | --- |
| 制定时刻表的人 | 上层轨迹生成程序 | 给出路点、路点时间和关节目标 |
| 根据时刻表计算当前位置的人 | JTC（`JointTrajectoryController`） | 按轨迹时间插值，计算当前周期的期望关节角 |
| 根据实际运行情况控制列车的人 | 控制柜内部的关节伺服控制器 | 读取关节反馈，驱动电机追踪收到的目标 |

因此，0～100 ms 之间的四次插值由 JTC 在上位机的控制循环中计算。它们是由两个路点推导出的中间目标，不是新增的路点，也不是人工逐次判断的结果。i10 硬件插件随后把 JTC 得到的当前目标交给控制柜，控制柜再根据实际关节位置执行底层闭环控制。JTC 怎样从状态接口读数、再把目标写入命令接口，见[第二章的接口说明](../02_ros2_control/README.md#interfaces)。

假设 20 ms 时 JTC 算出的期望角为 0.010 rad，读到的实际角为 0.009 rad，跟踪误差就是 0.001 rad。在本例的位置控制配置下，轨迹继续正常执行，到 40 ms 时 JTC 仍给出 0.020 rad，不会把上一次的误差加进去，改成 0.021 rad。

从 20 ms 读到的 0.009 rad 到 40 ms 的目标 0.020 rad，关节一共需要转过 0.011 rad。到了 40 ms 究竟还差多少，要用那一轮读到的角度来算。下一章会[对照这两个减法](../02_ros2_control/README.md#cycle)。

这就是闭环补偿的含义。补偿通常发生在控制柜内部的伺服控制过程中，控制器根据目标位置和实际反馈调整电机输出，让关节尽量追上当前目标。它不保证一个 20 ms 周期就把误差完全消除。(实际上，上位机的轨迹更新频率和底层伺服控制频率是两个不同的概念。)

再看 i10。50 Hz 对应的名义周期是 0.020 s，因此 18.233804 ÷ 0.020 ≈ 912 个周期。但循环耗时会有波动，启动时还要等待伺服模式就绪，不能据此认定 SDK 一定调用了 912 次。该轨迹还为路点提供速度和加速度，JTC 使用五次样条插值计算中间目标时会用到这些数据。

## 2. 一张目标表是怎样交到机械臂手里的？

把上位机里的软件展开，沿着这次 i10 的**伺服执行路线**看每一步把什么交给了谁。

```mermaid
%%{init: {"theme": "base", "themeVariables": {"fontFamily": "Arial, sans-serif", "primaryColor": "#eef2ff", "primaryTextColor": "#172033", "primaryBorderColor": "#5367b8", "lineColor": "#53617a", "secondaryColor": "#f7f9fc", "tertiaryColor": "#ffffff", "clusterBkg": "#f7f9fc", "clusterBorder": "#8794b8", "edgeLabelBackground": "#ffffff"}}}%%
flowchart TB
    subgraph HOST[上位机]
        TASK[任务程序<br/>右臂末端沿给定轴走一小段]
        EXEC[执行程序<br/>构造六关节轨迹并提交 Action 目标]
        JTC[轨迹控制器 JTC<br/>按时间插值，计算本周期的六个目标角]
        HW[i10 硬件插件<br/>检查执行许可]
        SDK[厂商 SDK<br/>servoJoint]
        TASK -->|规划、定时、检查| EXEC
        EXEC -->|FollowJointTrajectory| JTC
        JTC -->|position 命令接口| HW
        HW --> SDK
    end

    CABINET[i10 控制柜与关节执行系统<br/>让各关节跟随目标]

    SDK -->|六轴目标角| CABINET
    CABINET -.->|关节位置、速度和模式| HW
    HW -.->|更新关节状态| JTC
    style HOST fill:#f7f9fc,stroke:#8794b8,color:#172033
    classDef component fill:#eef2ff,stroke:#5367b8,color:#172033,stroke-width:1px
    class TASK,EXEC,JTC,HW,SDK component
    style CABINET fill:#fff3d8,stroke:#ab7324,color:#513711
    linkStyle default stroke-width:2px
```

图中的 JTC 和 i10 硬件插件都在上位机上，运行在 [`ros2_control` 控制框架](../02_ros2_control/README.md#developer-overview)中。框架提供统一的关节接口，硬件插件通过厂商 SDK 与 i10 控制柜通信。这里先看交接关系即可，控制器管理器怎样调度 JTC、资源管理器怎样管理接口，可在[第二章的组件图](../02_ros2_control/README.md#developer-overview)中继续查看。图中有三个名称容易混为一谈。

| 名字 | 可以把它理解为 | 在本例中做什么 |
| --- | --- | --- |
| `FollowJointTrajectory` | 一套 ROS 2 Action 接口约定 | 规定轨迹目标、过程反馈和最终结果怎样表达 |
| `JointTrajectoryController`，简称 JTC | 实现上述接口的一个控制器插件 | 接收整条轨迹，每次更新时计算当前关节目标并检查误差 |
| `servoJoint` | 这个厂商 SDK 的一次函数调用 | 本项目在伺服就绪后，用它交付当前一组六轴目标 |

### JTC 和伺服控制器分别控制什么

文中出现的两个“控制器”位于不同层次，控制对象和输出也不同。

| 组件 | 所在位置 | 输入 | 输出 | 主要职责 |
| --- | --- | --- | --- | --- |
| JTC | 上位机的 `ros2_control` 中 | 带时间的关节轨迹和当前轨迹时间 | 当前时刻的期望关节角 | 对轨迹插值，推进执行时间，检查 Action 反馈和误差 |
| i10 硬件插件 | 上位机的 `ros2_control` 中 | JTC 的位置命令和控制柜反馈 | 厂商 SDK 调用和上位机状态接口 | 连接统一的硬件接口与 i10 SDK，执行读写和状态转换 |
| 控制柜内的伺服控制器 | i10 控制柜内部 | 期望关节角、编码器测得的实际位置和速度 | 电机驱动所需的底层控制量 | 调节电机输出，让真实关节追踪期望角度 |

以示例中的 20 ms 为例，JTC 根据轨迹时间给出 0.010 rad。若编码器反馈只有 0.009 rad，JTC 在 40 ms 时仍按原轨迹计算 0.020 rad。控制柜内的伺服控制器拿到这个目标后，再结合实际位置调节电机输出，逐步减小跟踪误差。JTC 负责计算“此刻应该到哪里”，伺服控制器负责实现“怎样让关节到那里”。当前资料能确认 JTC 的轨迹处理和硬件插件的 SDK 调用，无法仅凭本文件确定控制柜内部伺服算法的具体形式和循环频率。

因此，**一个 Action 目标可能触发多次 SDK 调用**。`goal_accepted` 只说明服务端接收并接受了任务。之后是否持续下发目标、机器人是否跟上，以及任务是否完成，都要查看对应记录。

### 用六轴数据读懂“目标”

这次试验所说的 2°，是末端绕规划轴转过的角度。规划程序结合机器人构型，计算六个关节如何配合。在轨迹文件中，每个路点包含一个相对时间，以及三组长度为 6 的数组，分别记录角度、角速度和角加速度，单位依次为 rad、rad/s 和 rad/s²。

~~~text
joint_names = [shoulder_joint, upperArm_joint, foreArm_joint,
               wrist1_joint,   wrist2_joint,   wrist3_joint]
第 1 点    t =  0.000000 s    positions[5] = 1.929227 rad
第 42 点   t = 18.233804 s    positions[5] = 1.850468 rad
~~~

数组下标从 0 开始，所以 `positions[5]` 是第六轴。它计划从 1.929227 rad 变到 1.850468 rad，变化量为 (1.850468 − 1.929227) × 180/π ≈ **−4.51°**。末端转过 2° 时，第六轴可能转过不同角度；其正负方向由第六轴自身的关节轴定义。若要得到末端运动，需要结合六轴位置和机器人模型计算[正运动学](../../kinematics/README.md)。

## 3. 每隔约 20 ms，上位机做了什么？

在 i10 项目的 `steady_control_node.cpp` 中，可以找到下面三行。控制循环会反复执行它们；即使正在等待任务，循环也可以继续读取状态。

~~~cpp
cm->read(execution_time, elapsed);
cm->update(execution_time, elapsed);
cm->write(execution_time, elapsed);
~~~

`cm` 是 Controller Manager（控制器管理器）。`execution_time` 表示本轮采用的执行时刻，`elapsed` 表示本轮与上一轮开始时刻之间实际经过的时间。该项目每轮只取一次时间，三步共用这组时间值。

| 步骤 | 这次 i10 的程序做了什么 | 哪个细节容易看错 |
| --- | --- | --- |
| **read** 读状态 | 硬件插件取出厂商 RTDE 状态流已送到本机的最新关节角和角速度 | 这一行读取缓存，采样发生在更早的时候 |
| **update** 算命令 | 运行已激活的控制器。JTC 根据轨迹时间求出六个期望角，写入位置命令接口 | 轨迹里的速度、加速度参与插值，往下交付的仍是位置目标 |
| **write** 交给设备 | 硬件插件检查执行许可、故障和伺服状态。正常运行时再调 SDK | 等待模式就绪时，本轮可以结束而不发点 |

Hardware Interface（硬件接口）把设备读写封装成统一的关节接口。Resource Manager（资源管理器）管理硬件组件及其接口，控制器管理器再据此为控制器分配所需接口。这里的三个名字和接口分配关系如果还不熟，可以查看[第二章的接口与控制器激活说明](../02_ros2_control/README.md#interfaces)。

**控制循环与反馈流有各自的频率。** 这套配置以 50 Hz 更新控制器。RTDE 用于控制柜持续向上位机提供状态数据，右臂驱动按 100 Hz 请求反馈。两次 `read` 之间可能已有多帧反馈到达，而日志只抽样保存部分数据。因此，即使状态持续更新，指令仍可能中断，相关记录见[时钟回拨案例](../cases/aubo_i10/README.md#clock)。

## 4. 怎样知道这条命令执行到了哪一步？

以成功记录中的 `goal_intent` 为 0 点，用主机事件日志的时间戳相减。下表列出的是**上位机记录各事件的时刻**，精度约为毫秒。它们与轨迹点的相对时间是两套时间，应分开理解。

| 经过时间 | 记录 | 此时能确认什么 |
| ---: | --- | --- |
| 0 | `goal_intent` | 执行程序记录发送意图，已准备好目标 |
| 约 1.42 ms | `goal_accepted` | Action 服务端已接收并接受目标 |
| 约 20.475 s | `arrived_and_stopped` | 执行程序已收到成功结果，并通过实际到位和停稳检查 |
| 约 20.512 s | `finished` | 本段执行收尾，状态为 completed |

**轨迹时长是 18.234 s，为什么约 20.475 s 才记录到位并停稳？** 程序发送前为起点衔接预留了 2 s，之后轨迹从起点运行到末点需要 18.234 s，两项合计约 20.234 s。多出的约 0.24 s 还包含时刻选取、结果返回和状态确认等因素。现有记录不足以把这段差值全部归因于网络延迟。

在回放中跳到约 10 s，观察第六轴时要分清下面三种角度。

- **轨迹期望角**来自 JTC 在当前轨迹时间的计算。程序比较同一条 Action 反馈里的 `desired` 和 `actual` 来检查跟踪误差。
- **控制柜目标角**来自设备反馈的 `controller_target_q_rad`。传输、缓存与设备内部处理都可能影响它。
- **实测关节角**来自 `q_rad`。回放显示的是同一帧里的控制柜目标和实测值。它们的差与程序统计的 Action 跟踪误差可能不同。

例如，回放第 5 个事件对应 **10.0819 s**。此时第六轴的控制柜目标约为 1.894543 rad，实测值约为 1.894737 rad，相差约 0.000194 rad，即 0.011°。第六轴此时正在减小角度，实测值略大于目标值，表示它尚未到达这一帧的目标角度。

如果要找出整个动作中六个关节的最大跟踪偏差，就需要检查各关节在所有时刻的 Action 反馈。这次试验记录到的最大跟踪误差约为 0.022°。动作结束后，程序还会单独检查是否到达末点并停稳。由于这次右手在净空中运动，要判断盖子是否实际转动，还需要另行观测盖子。

## 5. 失败时先找最后一个成功的步骤

同一天的另一次试验从相同的六轴位置出发。上层收到目标已接受的消息后，控制柜报错 30017。先将两次记录对齐到驱动**开始请求进入伺服模式**的时刻。下表中的时间是主机单调时钟的相对时间。

| 驱动记录 | 2° 净空试验 | 另一轮启动失败 |
| --- | ---: | ---: |
| 发起模式切换 | 0 ms | 0 ms |
| 切换请求返回 0 | 1.979 ms | 0.637 ms |
| 收到首个异常反馈 | 无 | 7.317 ms |
| 驱动确认模式已就绪 | 21.411 ms | 未记录 |
| 进入首条 `servoJoint` 调用 | 21.411 ms | 未发生 |
| 首条调用返回 0 | 22.662 ms | 未发生 |

两次记录的关键差别，是伺服切换请求返回后，驱动是否确认模式就绪。失败这次在第一条伺服指令发出前就收到异常反馈。因此，排查时应先看模式切换期间控制柜比较了哪两组目标；单独检查轨迹中段的路点无法解释这段时序。两次试验的启动条件还有其他差异，仅凭此表不能确定故障原因。

[对照两次启动](execution_lab.html#startup) · [控制柜记录与未决问题](../cases/aubo_i10/README.md#startup)

## 6. 换成 MoveIt 或学习策略，哪些部分会变？

| 上层入口 | 交付的内容 | 谁继续推进运动 |
| --- | --- | --- |
| 本仓库 [Panda 的 MoveIt 配置](../../manipulation/02_moveit_setup/README.md) | 应用调用 `execute(plan)`，MoveIt 执行组件按配置发送轨迹 | JTC → 假硬件 GenericSystem，便于检查软件连接 |
| i10 伺服路线 | 自己的 Python 执行程序直接构造 Action 目标 | JTC → i10 插件 → 控制柜 |
| i10 [缓存路线](../cases/aubo_i10/README.md#buffer) | 上位机通过 SDK 分批上传轨迹，再请求求值 | 缓存有效后才可请求控制柜执行。所列失败试验止于求值 |
| [18.6 推方块](../../machine_learning/18_imitation_learning/06_visual_demonstrations.md) | 视觉策略输出平面位移增量，程序加上推头当前位置并限幅 | 将二维位置目标写入 MuJoCo 的 `data.ctrl`，推进 25 个 2 ms 仿真步 |

以 [18.9](../../machine_learning/18_imitation_learning/09_action_chunks.md) 的教学设置为例，策略每 50 ms 预测一条动作，连续执行两条后再重新预测。因此，**动作之间的间隔是 50 ms，重新获取图像并预测的间隔是 100 ms**。i10 的 20 ms 则是另一套系统的控制周期。若要把策略接到六轴机械臂，还需定义末端运动方式、将动作转换成关节目标的方法、目标更新时间，以及过期动作的处理方式。直接把模型输出数组当作六轴轨迹，会把单位、维度和时间含义混在一起。

<details>
<summary>按需查阅 · 沿源码找出每一次交接</summary>

外部工程 `i10_rh56_refueling_ws/` 可按下表搜索。路径指向本次核对的实现，试验数据以[案例索引](../cases/aubo_i10/README.md)列出的历史文件为准。

| 文件 | 搜索内容 | 阅读重点 |
| --- | --- | --- |
| `tools/arm_execution_worker.py` | `FollowJointTrajectory.Goal()`、`send_goal_async`、`monitor.settled` | 添加 42 个点的循环在发送前完成。客户端等待结果，再确认实际状态 |
| `src/cap_arm_execution/config/controllers.yaml` | `arm_controller`、`command_interfaces` | 关节顺序、位置命令与两种状态 |
| `src/cap_arm_execution/launch/right_arm.launch.py` | `steady_control_node` | 启动的控制入口和专用执行时钟 |
| `src/cap_arm_execution/src/steady_control_node.cpp` | `cm->read` | 周期循环与时钟发布位于不同线程 |
| `tools/aubo_driver_vendor/aubo_ros2_driver/src/aubo_hardware_interface.cpp` | `AuboHardwareInterface::write` | 哪些分支提前返回，在哪里记录 SDK 调用前后的事件 |

本仓库可以对照 [MoveIt 执行调用](../../manipulation/packages/hello_moveit/src/hello_moveit.cpp)、[控制器映射](../../manipulation/packages/panda_moveit_config/config/moveit_controllers.yaml)与[推方块执行循环](../../machine_learning/18_imitation_learning/src/visual_demonstrations.py)。各自的输入不同，都要找到最后写入目标的位置和取得实际反馈的位置。

ROS 2 Humble 接口参考包括 [ros2_control 架构](https://control.ros.org/humble/doc/getting_started/getting_started.html)、[JTC 命令接口与 Action](https://control.ros.org/humble/doc/ros2_controllers/joint_trajectory_controller/doc/userdoc.html)和[轨迹插值](https://control.ros.org/humble/doc/ros2_controllers/joint_trajectory_controller/doc/trajectory.html)。

</details>

**复习时先问三句。** 上层交了一条什么命令？谁在什么时刻把它变成关节目标？哪条反馈能证明它已经执行？用这三个问题读日志，通常就能决定下一步查哪一层。若其中的“接口”“控制器状态”或“读写顺序”还看不清，接着阅读[02 · ROS 2 Control 控制架构](../02_ros2_control/README.md)，那里补充了这些概念和一组可运行的假硬件验证。

[下一章 · ROS 2 Control 控制架构](../02_ros2_control/README.md) · [专题目录](../README.md)
