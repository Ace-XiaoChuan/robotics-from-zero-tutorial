# Robotics From Zero Tutorial

本文行数：64行，预期阅读时长：5分钟

这是个人机器人工程学习笔记与源码仓库。长期目标是让机器人帮助人承担危险、繁琐、重复的劳动，从家庭整理到工业操作。这里重点研究机器人怎样从示教中学会操作，在环境变化后继续完成任务，并在失败时调整做法。

## 从哪里开始

- [知识索引](doc/README.md)：按问题找到对应笔记。
- [机器人学习路线图](#robot-learning)：选择下一项能力和验证任务。
- [机械臂运动执行](src/motion_execution/README.md)：从一条轨迹追到关节反馈，用 i10 真机记录学习排错。
- [基础知识路线](doc/learning-roadmap.md)：了解各主题之间的关系。
- [教程与源码目录](src/README.md)：查找案例、程序和配置。

<a id="robot-learning"></a>

## 机器人学习路线图

**近期从[视觉行为克隆（BC）](src/machine_learning/18_imitation_learning/README.md#visual-bc)过渡到 [ACT](src/machine_learning/18_imitation_learning/README.md#act)，下一步重点学 Diffusion Policy。** 能解释推方块时图像如何影响动作、怎样做闭环对照，就从 [18.9 动作分块](src/machine_learning/18_imitation_learning/09_action_chunks.md)继续。遇到数据和评估问题再回查 18.1～18.5。

下表按机器人要获得的能力安排学习。各阶段用时为估计值，第三阶段的仿真实验可以从第一阶段开始积累。每个阶段都能在没有真机的条件下推进。

| 阶段 | 机器人要学会什么 | 怎样验证 |
| --- | --- | --- |
| 1 · 视觉 BC 与 ACT（1～2 个月） | 看图把方块推到目标并停稳。理解 Transformer、CVAE、动作分块和时间集成 | 用[同一批初态](src/machine_learning/18_imitation_learning/13_policy_comparison.md)比较单步 BC、分块 MLP 和 ACT，找一组加入时间集成后成败互换的轨迹，定位命令从哪一步开始分歧 |
| 2 · 生成式策略（2～3 个月） | 障碍物两侧都能通过时，选一条可行路线并持续执行。从[条件扩散](src/machine_learning/17_generative_models/README.md)进入 DDPM、DDIM、Diffusion Policy，再学 Flow Matching | 加入左右绕行示教，对照回归与生成策略，记录碰撞、途中换向、成功率和推理耗时。改变执行步数，观察遇到扰动后多久能修正 |
| 3 · 单臂到双臂（2～3 个月，可交叉） | 从单臂抓放到双臂协作，例如一手固定容器、另一手操作盖子 | 在 [MuJoCo](src/simulation/README.md) 串起[采集与回放](src/data_collection/README.md)、训练和独立评估。改变物体初始位姿，定位偏差出现在感知、接触还是双臂配合阶段，并检查能否恢复 |
| 4 · 多任务与自主决策（2～3 个月） | 按指令整理桌面，选择目标、组合技能并检查结果 | 比较[视觉语言动作模型（VLA）](src/machine_learning/16_vision_language/05_robotics_vla.md)与机器人操作智能体（RUA）调用已有技能的方案。换指令、物体组合或制造一次抓取失败，分别记录选错目标、执行失败与恢复结果 |

### 怎样持续推进

- **实验贯穿各阶段。** 保留能复位的任务、简单基线和失败轨迹。每次先预测一项改动的影响，再记录配置、成功数与尝试数、误差、耗时和失败原因，整理成可复现的案例。需要通过交互改善接触控制或纠错能力时，再引入[强化学习](src/machine_learning/19_reinforcement_learning/README.md)。
- **有设备时接入真机。** 先验证遥操作、同步采集和回放，再从单项技能转向双臂协同与灵巧操作。轮式平台可用后，再研究移动到合适位置、重新定位和操作。仿真与真机分别[评估](src/machine_learning/20_generalization_sim2real/README.md)。
- **每月复盘一次。** 可按 70% 深入主线、20% 探索前沿、10% 整理复盘分配学习时间。现在就可以关注 RUA、VLA 和世界模型。读到新工作时，先看它解决了哪种失败、证据来自仿真还是真机，以及能否用现有资源做一次对照。

按方法查阅[机械臂操作学习路线](src/machine_learning/robot_learning_roadmap.md)，按实验查阅[第十八章实践目录](src/machine_learning/18_imitation_learning/README.md#practice-outline)。

## 阶段学习方式

系统学习一个主题时，默认按 **阅读教程 → 问答查漏补缺 → 综合实践 → 结束** 进行。一组相关教程可以合成一个阶段。

先独立阅读，再围绕易混点做有限轮问答。开始前说明总轮数、题数和主题，每轮标明进度。答错时结合例子讲清原因，不自动加题。最后一轮用一个新任务综合运用所学，评审后总结已掌握和待巩固的内容，把关键解释补回对应笔记，明确结束本阶段。

## 主题入口

| 主题 | 内容 |
| --- | --- |
| [工程基础](src/foundations/engineering/README.md) | 路径、Git、数值数据、构建与调试 |
| [空间数学](src/foundations/spatial_math/README.md) | 向量、旋转、坐标变换、位姿误差与数值求解 |
| [ROS 2](src/ros2/README.md) | 节点通信、参数、launch、TF 与时间 |
| [模型与仿真](src/simulation/README.md) | MuJoCo 十二章：场景、状态、执行器、接触、观测与排错 |
| [运动学](src/kinematics/README.md) | 正逆运动学、Jacobian、奇异性与工作空间 |
| [动力学与控制](src/control/README.md) | 力矩、关节耦合、动力学计算、轨迹与反馈控制 |
| [感知与估计](src/perception/README.md) | 相机标定、目标位姿、测量误差、滤波与时间对齐 |
| [规划与操作](src/manipulation/README.md) | 运动规划、MoveIt、MTC 与抓放 |
| [运动执行与控制系统](src/motion_execution/README.md) | ros2_control、轨迹执行、时钟、伺服与故障诊断 |
| [数据采集](src/data_collection/README.md) | 图像、机器人状态与 episode 保存 |
| [机器学习](src/machine_learning/README.md) | 从分类、回归到 VLM、模仿学习与强化学习 |

## 仓库内容

`doc/` 保存导航和写作样板，`src/` 按主题保存教程、源码与小型配置。案例的依赖、模型路径和运行方法写在各自的 README 中；数据集、模型权重和运行环境按需要另行准备。

新增笔记参考[文档样板](doc/lesson-template.md)，本地协作约定在 `AGENTS.md` 中维护。
