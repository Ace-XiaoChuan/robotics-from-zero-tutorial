# 运动执行与控制系统

本文行数：30行，预期阅读时长：3分钟

**一条轨迹已经规划成功，机械臂为什么还会不动、走得很慢，或者走到一半停下？** 这个专题沿着运动请求往下查到控制柜，再沿着反馈查回应用程序。目标是能读懂设备接口、判断运行到了哪一步，并用日志定位故障。

从 [01 机械臂运动执行全貌](01_execution_overview/README.md) 开始。用 AUBO i10 右臂的一次真实执行认识各层，再看一次启动失败。读者只需知道关节角和函数调用的含义。全部案例均可离线阅读。

## 学习顺序

先读 01～03。从一次 i10 运动了解执行过程，用 Panda 假硬件看清关节接口，再对照两次断发记录，判断控制线程何时醒来、醒来后查轨迹的哪一刻。04～06 沿着同一条命令，看看目标角怎样算出来、何时要交付、怎样送到控制柜。07 追到电机和编码器，看看目标正确时关节为什么还会落后。最后用 08 的启动报警和两次断发练习读日志。

| 顺序 | 要能回答的问题 | 案例与交互笔记 |
| --- | --- | --- |
| [01 运动执行全貌](01_execution_overview/README.md) | 谁收整条轨迹？谁每隔约 20 ms 更新一次目标？ | 2° 净空试验与启动失败 |
| [02 ROS 2 Control 控制架构](02_ros2_control/README.md) | 谁调度 JTC？同名的 `position` 接口，哪个写目标、哪个读反馈？ | 右臂控制循环与[四种反馈路径](02_ros2_control/README.md#feedback) |
| [03 时间系统与时钟同步](03_time_and_clocks/README.md) | 谁按周期执行，谁收到消息才处理？哪些时间可以相减？ | [反馈过期](03_time_and_clocks/README.md#freshness)、[墙钟回拨与返回码 −13](03_time_and_clocks/clock_lab.html#history) |
| [04 轨迹生成与执行](04_trajectory_execution/README.md) | 路点怎样变成连续目标？怎样判断中止、抢占与完成？ | [速度上限 10°/s，样条峰值约 0.398°/s](04_trajectory_execution/README.md#speed) · [轨迹实验台](04_trajectory_execution/trajectory_lab.html) |
| [05 实时控制](05_realtime_control/README.md) | 平均 50 Hz，每一轮都准时吗？晚启动和等锁怎样影响目标角？ | [周期与抖动](05_realtime_control/realtime_lab.html#period) · [放大一轮控制](05_realtime_control/realtime_lab.html#timing) |
| [06 工业通信与厂商控制器](06_industrial_communication/README.md) | 软件按周期发点和控制柜执行缓存有什么区别？ | [队列满](06_industrial_communication/README.md#servo) · [69 次追加回放](06_industrial_communication/communication_lab.html#buffer) · [求值对照](06_industrial_communication/communication_lab.html#compare) |
| [07 电机、驱动与关节伺服](07_motor_and_servo/README.md) | 上位机只给角度，谁决定电机出多大的力？ | [第六轴反馈](01_execution_overview/execution_lab.html#run) · [各层控制频率](07_motor_and_servo/README.md#rates) · [力矩限幅对照](07_motor_and_servo/README.md#limit) |
| [08 综合故障诊断](08_fault_diagnosis/README.md) | 报警说目标突变，关节真的转了近 77° 吗？ | [30017 启动对照](08_fault_diagnosis/README.md#startup) · [故障速查](08_fault_diagnosis/README.md#lookup) · [两次返回 −13](08_fault_diagnosis/README.md#practice) |

## 按问题查阅

- **谁决定下一步动作？** [模仿学习](../machine_learning/18_imitation_learning/README.md)讲策略输出，[运动规划](../manipulation/README.md)讲路径和约束。接入执行系统时，先核对动作语义、单位、关节顺序与时间。
- **目标发出后，谁负责跟上？** [控制与约束](../control/06_control_constraints/README.md)讲反馈与限幅，[仿真控制链](../simulation/mujoco/control_flow_reference.md)对照假硬件和物理仿真。
- **想直接查某一次报错？** [i10 案例索引](cases/aubo_i10/README.md)保留关键数值、出处和未决问题。[离线回放](01_execution_overview/execution_lab.html)可逐步查看真实记录。

[学习路线](../../doc/learning-roadmap.md#motion-execution) · [源码目录](../README.md)
