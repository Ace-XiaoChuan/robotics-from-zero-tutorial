# 运动执行与控制系统

本文行数：30行，预期阅读时长：3分钟

**一条轨迹已经规划成功，机械臂为什么还会不动、走得很慢，或者走到一半停下？** 这个专题沿着运动请求往下查到控制柜，再沿着反馈查回应用程序。目标是能读懂设备接口、判断运行到了哪一步，并用日志定位故障。

从 [01 机械臂运动执行全貌](01_execution_overview/README.md) 开始。用 AUBO i10 右臂的一次真实执行认识各层，再看一次启动失败。读者只需知道关节角和函数调用的含义。全部案例均可离线阅读。

## 学习顺序

先读 01～03，从一次 i10 运动了解执行过程，用 Panda 假硬件看清关节接口，再对照两次断发记录，判断控制线程何时醒来、醒来后查轨迹的哪一刻。04～08 提供导读和案例。04 重点看轨迹插值与执行，05～07 学到能看懂配置、识别现象和选择下一项检查即可。最后用 08 串起来。

| 顺序 | 要能回答的问题 | i10 案例 |
| --- | --- | --- |
| [01 运动执行全貌](01_execution_overview/README.md) | 谁收整条轨迹？谁每隔约 20 ms 更新一次目标？ | 2° 净空试验与启动失败 |
| [02 ROS 2 Control 控制架构](02_ros2_control/README.md) | 谁调度 JTC？同名的 `position` 接口，哪个写目标、哪个读反馈？ | 右臂控制循环与反馈过期 |
| [03 时间系统与时钟同步](03_time_and_clocks/README.md) | 哪些时间可以相减？为什么反馈还在，指令却断了？ | [墙钟回拨与返回码 −13](03_time_and_clocks/clock_lab.html#history) |
| [04 轨迹生成与执行](04_trajectory_execution/README.md) | 路点怎样变成连续目标？怎样判断中止、抢占与完成？ | 速度上限 10°/s，样条峰值约 0.398°/s |
| [05 实时控制](05_realtime_control/README.md) | 怎样区分周期、延迟和抖动？还缺哪个时间戳？ | 改用单调时钟后的一次 351 ms 间隔 |
| [06 工业通信与厂商控制器](06_industrial_communication/README.md) | 软件按周期发点和控制柜执行缓存有什么区别？ | 队列满、缓存求值失败 |
| [07 电机与关节伺服](07_motor_and_servo/README.md) | 目标值、编码器反馈和实际运动有什么关系？ | 对照第六轴目标与实测 |
| [08 综合故障诊断](08_fault_diagnosis/README.md) | 能把故障定位到哪个阶段？还需要什么证据？ | 30017 目标位置突然改变 |

## 按问题查阅

- **谁决定下一步动作？** [模仿学习](../machine_learning/18_imitation_learning/README.md)讲策略输出，[运动规划](../manipulation/README.md)讲路径和约束。接入执行系统时，先核对动作语义、单位、关节顺序与时间。
- **目标发出后，谁负责跟上？** [控制与约束](../control/06_control_constraints/README.md)讲反馈与限幅，[仿真控制链](../simulation/mujoco/control_flow_reference.md)对照假硬件和物理仿真。
- **想直接查某一次报错？** [i10 案例索引](cases/aubo_i10/README.md)保留关键数值、出处和未决问题。[离线回放](01_execution_overview/execution_lab.html)可逐步查看真实记录。

[学习路线](../../doc/learning-roadmap.md#motion-execution) · [源码目录](../README.md)
