# 04 轨迹生成、时间参数化与执行

本文行数：342行，预期阅读时长：23分钟

<a id="developer-overview"></a>

## 1. 过去了 60% 的时间，关节就该转过 60% 的角度吗？

[上一章](../03_time_and_clocks/README.md#progress)里，我们让一个关节从 0 rad 转到 0.050 rad，给它 100 ms。到了 60 ms，我们算出的目标角是 $0.050 \times 60/100 = 0.030$ rad。

这一步其实假设了关节匀速转动。如果希望它慢慢起步，快到终点时再减速，60 ms 时的目标角就得重新算了。

<a id="interpolation"></a>

### 速度留空和填 0，有什么区别？

关节从零位出发。上位机给关节轨迹控制器（JTC）发了两个路点。一个写着“0 ms 时在 0 rad”，另一个写着“100 ms 时到 0.050 rad”。假设控制器每 20 ms 更新一次，每次更新时的目标角就由 JTC 根据这两个路点算出来。这个过程叫**插值**。

在 ROS 2 里，每个路点除了写角度，还可以写速度。在这个单关节例子里，速度数组留空和填一个零，意思差得很远。

- `velocities = []` 表示“我只告诉你角度，没指定速度”。在 JTC 的样条插值模式下，两个路点都这样写，目标角就会匀速增加，每 20 ms 增加 0.010 rad。
- `velocities = [0.0]` 表示“到这个路点时，速度要等于零”。两个路点都这样写，就要求关节从静止起步，到终点时刚好停下。中间仍然可以加速、减速。

再试第三种写法，把起点和终点的加速度也都填成 0。下面是 JTC 算出的目标角，单位为 rad。

| 经过时间 | 只给角度 | 两端速度为零 | 两端速度、加速度都为零 |
| ---: | ---: | ---: | ---: |
| 0 ms | 0 | 0 | 0 |
| 20 ms | 0.010000 | 0.005200 | 0.002896 |
| 40 ms | 0.020000 | 0.017600 | 0.015872 |
| 60 ms | **0.030000** | **0.032400** | **0.034128** |
| 80 ms | 0.040000 | 0.044800 | 0.047104 |
| 100 ms | 0.050000 | 0.050000 | 0.050000 |

看最右边一列。最初 20 ms，目标角只增加了约 0.003 rad。最后 20 ms 也只增加了约 0.003 rad。可从 40 到 60 ms，同样长的一段时间里，目标角增加了 **0.018256 rad**，是起步时的六倍多。

原因就在于我们给的总时间没变。起步和停车时转得少，中间就得转得快一些，才能赶在 100 ms 时到达。所以同样过了 60 ms，匀速时应该转到 0.030 rad，第三种写法给出的目标角却是 0.034128 rad。

### 线性、三次、五次插值，分别对应上面三列

如果把时间画在横轴上，目标角画在纵轴上，第一种写法画出来是直线，后两种是两头平、中间陡的曲线。JTC 用多项式来描述每一段曲线，再把各段接起来，这就是**样条**（spline）。这里说的“三次”和“五次”，指的就是多项式的最高次数。众所周知，x次多项式可以有x+1个系数，那么：

- **线性插值**只用两端的角度。总条件数为2，因此至少是一次。相邻两段直线的斜率可以不同，所以经过中间路点时，目标速度可能突然改变。
- **三次插值**还要满足两端指定的速度。需要满足两端的角度、两端的速度，这就是四个条件，所以至少是三次。前一段结束和后一段开始时共用同一个速度，关节可以平顺地通过这个路点。
- **五次插值**连两端的加速度也要满足。同理就是五次。这样在两段相接的地方，位置、速度和加速度都能连续。

比如，你希望机械臂沿着桌面连续擦过去，途中给了 50 个路点。如果为了把数组填满，给每个路点的速度都填了 0，就相当于要求机械臂一路上反复减速到零。遇到动作一顿一顿的情况，可以先查这些中间路点的速度是怎么填的。

### 每隔 20 ms 检查一次，会漏掉什么？

假设速度上限是 0.90 rad/s。上表最后一列用的是五次插值，40 ms 和 60 ms 时的目标速度都是 0.864 rad/s。单看这两次更新，速度都在允许范围内。

可如果沿着曲线往中间找，**50 ms 时速度达到了 0.9375 rad/s，已经超限了。**

这里说的 0.9375 rad/s 是根据轨迹算出来的。按 i10 的位置控制方式，JTC 每次只写目标角。假设它从 0 ms 开始每 20 ms 更新一次，那么 50 ms 时，位置命令接口里还是上一次写入的 0.015872 rad。此时关节实际转到了哪里、转得多快，都要看反馈。

[打开轨迹实验台](trajectory_lab.html#curve)，点三次“下一步”停在 50 ms，再切换右上角的插值方式。三条曲线此时都经过 0.025 rad，但速度各不相同。

<details>
<summary>0.034128 rad 和 0.9375 rad/s 是怎么算的？</summary>

本例采用 `interpolation_method: splines`。表中角度用本机 ROS 2 Humble 的 JTC 2.52.1 `Trajectory::sample` 离线核对过。下面手算五次插值这一列。

设这段运动从 $t_0$ 开始，到 $t_1$ 结束，时长 $T=t_1-t_0$，单位为秒。关节要从 $q_0$ 转到 $q_1$，总共转过 $\Delta q=q_1-q_0$ rad。我们把时间和角度各写成一个比例。

- $u=(t-t_0)/T$ 表示这段时间已经过了多少。60 ms 时，$u=0.6$。
- $s(u)$ 表示已经转过总角度的多少。只要知道这个比例，就能算出 $q(t)=q_0+\Delta q\,s(u)$。

匀速时 $s=u$。现在要让起点和终点速度都为零，也就是 $s'(0)=s'(1)=0$。再加上 $s(0)=0$ 和 $s(1)=1$，四个条件恰好可以确定一个三次多项式 $s=3u^2-2u^3$。这里的撇号表示对 $u$ 求导。

如果再要求两端的加速度为零，就多了 $s''(0)=s''(1)=0$ 两个条件。用五次多项式来满足这六个条件。由于起点的位置比例、一阶导数和二阶导数都是零，常数项、一次项和二次项的系数也都是零。剩下

$$
s(u)=bu^3+cu^4+du^5.
$$

把 $u=1$ 分别代入 $s$、$s'$ 和 $s''$，得到

$$
b+c+d=1,\qquad 3b+4c+5d=0,\qquad 6b+12c+20d=0.
$$

解得 $b=10,c=-15,d=6$。代入 $u=0.6$，算出 $s=0.68256$。所以 60 ms 时目标角是 $0.050\times0.68256=0.034128$ rad。

速度要对时间求导。因为 $du/dt=1/T$，每求一次时间导数就多一个 $1/T$。

$$
\dot q=\frac{\Delta q}{T}\,30u^2(1-u)^2,\qquad
\ddot q=\frac{\Delta q}{T^2}\,60u(1-u)(1-2u).
$$

这段运动在 $u=0.5$ 之前加速，之后减速，最快就在正中间。把 $\Delta q=0.050$ rad 和 $T=0.100$ s 代入，最大速度为 $0.5\times1.875=0.9375$ rad/s。上式针对两端速度和加速度都为零的情况。路点上给了其他值，就要用那些值重新求系数。

</details>

<a id="timing"></a>

## 2. 这 100 ms 是谁定的？

100 ms 是我们举例时自己定的。既然刚才那条曲线会超速，能不能改一下时间，让关节转得慢一点？

可以。把终点的时间从 100 ms 改成 105 ms，其他条件保持不变。同样的角度多花了 5 ms 去转，最高速度就降到了 $0.9375 \times 100/105 \approx 0.893$ rad/s，满足了速度要求。接下来还要检查加速度。

如果只把控制周期从 20 ms 改成 10 ms 呢？这回 JTC 会在 50 ms 更新一次，能看到 0.9375 rad/s 这个峰值了。可我们仍然要求它在 100 ms 时到达，峰值一点也没降。

用 MoveIt 做运动规划时，规划器可以先算出机械臂要依次经过哪几组关节角，这就有了**路径**。接下来，程序要根据各关节允许的速度、加速度等条件，算出每个路点该在什么时候到达。这一步叫**时间参数化**。有了这份时间安排，路径就变成了可以按时间执行的**轨迹**。

### 为什么六个关节共用一个到达时间？

想象机械臂正端着一杯水往前送。肩关节往前转的同时，腕关节也得跟着调节角度，杯口才能保持水平。假如手腕先转完，肩关节还在慢慢转，即使最后两个关节都准确到位，中途杯子也可能已经歪了。

所以一个路点要写清楚**到了这个时刻，六个关节分别应该转到哪里**。六个角度合在一起才描述了机械臂此刻的姿态。至于两点之间杯口能否一直保持水平，还要检查插值出来的姿态。

举个只算两轴的例子。肩关节要转 0.04 rad，速度上限是 0.2 rad/s，至少需要 0.2 s。腕关节要转 0.01 rad，上限是 0.1 rad/s，至少需要 0.1 s。两轴同时出发，下一组角度最早也得安排在 0.2 s 之后。如果还要从静止起步、减速停下，就得再多留一些时间。

<a id="message"></a>

<details>
<summary>在 MoveIt 里，怎样找到这张表？</summary>

在本仓库的 [hello_moveit.cpp](../../manipulation/packages/hello_moveit/src/hello_moveit.cpp) 里找到 `move_group_interface.plan(msg)`。规划成功后，程序先画出轨迹，再调用 `execute(plan)`。在画图的地方展开 `plan.trajectory_.joint_trajectory`，就可以看到关节名和每个路点的数据。

假设其中有个转动关节叫 A。要看它在第二个路点的目标角，先从 `joint_names` 找到 A 的下标 `j`，再读 `points[1].positions[j]`。这里的角度相对于关节零位，单位为 rad。它已经是目标角，不需要再加上前一个路点的角度。

| 想知道什么 | 读哪个字段 |
| --- | --- |
| 从哪个时刻开始计时 | `header.stamp`。填零时，这版 JTC 以首次采样时刻为起点，见[第 03 章](../03_time_and_clocks/README.md#progress) |
| 从开始到这个路点要多久 | `time_from_start`，换成秒为 `sec + nanosec × 10⁻⁹` |
| 经过这个路点时要转多快 | `velocities[j]`，单位 rad/s。先确认数组有值 |
| 这时角速度要怎样变化 | `accelerations[j]`，单位 rad/s²。同样要先检查数组 |

例如三个路点的时间分别是 0、40、100 ms。第二段从 40 ms 开始，到 100 ms 结束，一共 60 ms。整条轨迹开始后 60 ms，第二段才走了 20 ms。用第二段的公式插值时，应代入 $u=(60-40)/(100-40)=1/3$。

再看一个容易漏掉的错误。消息里的关节名是 `[B, A]`，位置是 `[0.01, 0.04]` rad。JTC 按本地的 `[A, B]` 顺序重新排列，得到 `[0.04, 0.01]` rad。如果发送端只交换关节名，忘了同时交换数值，数组长度照样正确，两个关节收到的角度却反了。

Panda 的规划限值见 [joint_limits.yaml](../../manipulation/packages/panda_moveit_config/config/joint_limits.yaml)。文件中速度和加速度的默认缩放因子都是 0.1。程序用缩放后的限制重新安排时间，每段究竟花多久，看相邻两个 `time_from_start` 的差。[MoveIt Humble 文档](https://moveit.picknik.ai/humble/doc/examples/time_parameterization/time_parameterization_tutorial.html)介绍了时间最优轨迹生成（TOTG）为什么还可能重新采样路径。

</details>

<details>
<summary>从提交轨迹到写入目标角，沿哪些函数看？</summary>

[第 02 章](../02_ros2_control/README.md#cycle)的 Panda 和 i10 都用 JTC，提交轨迹的程序不同。

- **Panda** 调用 `execute(plan)` 后，MoveIt 按[控制器映射](../../manipulation/packages/panda_moveit_config/config/moveit_controllers.yaml)把七个关节的轨迹交给 `panda_arm_controller`。[控制器配置](../../manipulation/packages/panda_moveit_config/config/ros2_controllers.yaml)指定它使用 JTC，控制循环为 100 Hz。示例程序检查了规划是否成功，但没有检查 `execute` 的返回值。
- **i10** 的执行程序直接构造 `FollowJointTrajectory.Goal`，发送到 `/right_arm/arm_controller/follow_joint_trajectory`。在外部工程 `i10_rh56_refueling_ws/` 中，发送代码在 `tools/arm_execution_worker.py`，控制器配置在 `src/cap_arm_execution/config/controllers.yaml`。控制循环为 50 Hz，读位置和速度，写位置。

i10 按 `shoulder_joint`、`upperArm_joint`、`foreArm_joint`、`wrist1_joint`、`wrist2_joint`、`wrist3_joint` 排列。$N$ 个路点各有六个角度、六个角速度、六个角加速度，构成三张 $N\times6$ 的表。程序要求数值有限，第一行时间为零，后面逐行递增。发送前把秒换成整数纳秒时，还要留意相邻两行会不会被舍入到同一时刻。

接下来可以按调用顺序看 Humble JTC 2.52.1 的源码。

1. [接收目标][receive]时，JTC 会[检查轨迹消息][validate]。如果关节名不认识、轨迹为空、时间没有严格递增，或指定了非零起始时刻且整条轨迹已经过期，JTC 可以直接拒绝请求。[接受目标后][accept]，JTC 保存轨迹和允许的跟踪误差。
2. [update][update] 按控制器的关节顺序排列数据并读取反馈。i10 配置为 `open_loop_control: false`。如果第一次更新时还没到第一个路点的预定时刻，JTC 可以从当前实测状态插值到第一个路点。这就是为什么预留 2 s 衔接时间，关节在这 2 s 里也可能运动。
3. [Trajectory::sample][sample] 找到当前时刻所在的那一段，调用 [interpolate_between_points][interp]。恰好到达最后一个路点或已经过了这个时刻，就直接取最后一行，缺失的速度和加速度补零。上面匀速的例子在 100 ms 之前速度是 0.5 rad/s，在 100 ms 这一刻返回 0。
4. [检查误差后][checks]，正常执行时 JTC 将 `state_desired_.positions` 写入位置命令接口。随后[硬件插件的 write](../02_ros2_control/README.md#cycle) 取出这些角度，决定是否调用厂商 API。

配置为 `none` 时，JTC 在第一个路点之前保持初始状态，在两个路点之间直接取下一个路点。可对照 [Humble 的插值图例](https://control.ros.org/humble/doc/ros2_controllers/joint_trajectory_controller/doc/trajectory.html)和[控制专题的轨迹推导](../../control/06_control_constraints/README.md)。

</details>

<a id="speed"></a>

## 3. i10 的速度上限设成了 10°/s，怎么还这么慢？

[12 月 8 日的一次 i10 试验](../cases/aubo_i10/README.md#speed)中，右臂在空中做旋转动作，转得很慢。要弄清楚是程序让它慢慢转，还是机械臂跟不上，先看发给 JTC 的轨迹里写了什么。

最后一个路点的时间是 **523.613 s**。也就是说，程序打算让机械臂花将近 9 分钟做完这个动作。再把六个关节的目标角随时间画成曲线，找出其中最陡的地方，算出来最快也只要求关节转 **0.398°/s**。

为什么给了 10°/s，却只用到 0.398°/s？这里还有一条要求，**关节的角速度每秒最多只能改变 0.5°/s**。这就是加速度上限 0.5°/s²。打个比方，假如从静止开始，一直按这个上限加速，光加速到 10°/s 就需要 20 秒。

### 哪个关节加速太快了？

最初，MoveIt 给这次动作安排了约 155 s。发送前，执行程序按 JTC 的五次插值算了一遍，发现第六个关节刚起步时，加速度就已经超限了。

这条轨迹有 4997 个路点。只看前两个，第六轴的加速度从 0 变到了 −1.035°/s²，间隔约 221 ms。如果以为这段运动中加速度的绝对值最大就是 1.035°/s²，就会低估问题的严重程度。

和刚才 50 ms 的例子一样，峰值藏在两点之间。轨迹开始后才过了约 **57 ms**，第六轴的目标加速度就达到了 **−3.508°/s²**，绝对值约为上限的 7 倍。

### 为什么从两分多钟变成了将近九分钟？

当时的程序有个简单的处理办法。只要发现一个关节在某一段转得太快，或者加速度太大，就把**整条轨迹**的时间拉长到原来的 1.5 倍，然后重新检查。还不行，就再乘一次 1.5。

| 程序检查了哪一版轨迹 | 计划用时 | 关节速度峰值 | 关节加速度峰值 |
| --- | ---: | ---: | ---: |
| MoveIt 最初给出的轨迹 | 155.145 s | 1.344°/s | 3.508°/s² |
| 第一次拉长时间 | 232.717 s | 0.896°/s | 1.559°/s² |
| 第二次拉长时间 | 349.075 s | 0.597°/s | 0.693°/s² |
| 第三次拉长时间 | 523.613 s | **0.398°/s** | **0.308°/s²** |

先看速度。原始轨迹中最快也只有 1.344°/s，早就满足了 10°/s 的要求。再看加速度。第二次放慢以后仍有 0.693°/s²，直到第三次才降到 0.5°/s² 以内。这样一来，哪怕只有起步时的一小段需要放慢，后面所有动作也都跟着慢了。

这些计算在机械臂动起来之前就完成了。实际执行的是最后一版轨迹，而且中途有人取消了动作。所以表里的 523.613 s 和 0.398°/s 都是计划值。实际转了多久、转得多快，要看执行日志和关节反馈。

[在实验台里看第六轴起步](trajectory_lab.html#stretch)。点一次“下一步”停在加速度绝对值最大的位置，再把右上角从“第二次”切到“第三次”，就能看见曲线最高处降到了红线以下。

<details>
<summary>时间拉长一倍，为什么速度减半，加速度却只剩四分之一？</summary>

假设原来有一段动作，关节用 1 s 从静止加速到 4°/s，平均加速度是 4°/s²。现在把这段动作按原样慢放一倍。到达同一个位置时，速度只有 2°/s，而且用了 2 s 才加到这个速度。平均加速度就变成了 $2/2=1$ °/s²。

一般地，原来的角度曲线为 $q(t)$。把时间拉长到原来的 $k$ 倍，新轨迹经过 $\tau$ 秒时，应该到达原轨迹 $\tau/k$ 秒时的位置。依次对 $\tau$ 求导，

$$
q_k(\tau)=q(\tau/k),\qquad
\dot q_k(\tau)=\frac{1}{k}\dot q(\tau/k),\qquad
\ddot q_k(\tau)=\frac{1}{k^2}\ddot q(\tau/k).
$$

所以旧程序把每个路点的时间乘 1.5，速度除以 1.5，加速度除以 2.25。只改时间而保留原来的非零速度和加速度，JTC 就得重新找一条能满足这些条件的曲线，形状也可能跟着变。

三次以后 $k=1.5^3=3.375$。原来第六轴在 57.441 ms 出现的加速度峰值，移到了 193.865 ms。峰值大小变成 $3.508426/3.375^2\approx0.308$ °/s²。

如果可以自由选择倍率，只考虑这两个上限，并且保持整条曲线形状不变，需要同时满足 $1.343722/k\le10$ 和 $3.508426/k^2\le0.5$。算下来，时间拉长到约 2.649 倍就够了。旧程序每次乘 1.5，从 2.25 倍直接跳到了 3.375 倍，所以还多花了一些时间。

</details>

<details>
<summary>表里的峰值从哪里来？现在的 i10 程序还会这样处理吗？</summary>

[案例 D](../cases/aubo_i10/README.md#speed)保留了原始文件的出处。旧版使用 MoveIt 的迭代抛物线时间参数化（IPTP）。轨迹文件里角度用 rad，复算时换成了度。上表每个峰值都取六个关节在整条曲线上的最大绝对值。第一行和最后一行由两份轨迹文件分别复算，中间两行按倍率换算，三次重试的结果来自历史诊断记录。

为什么值得逐段算？原始文件里所有路点的加速度绝对值最大只有 1.065°/s²。第一次放慢后，这些路点上最大只有 0.473°/s²，看起来都合格了。用曲线算，第一段里却还有 1.559°/s²。最终轨迹的速度峰值则出现在第六轴约 8.863 s 处。

当前外部工程 `i10_rh56_refueling_ws/` 已经改了做法。

- `src/cap_arm_execution/src/prepare_trajectory.cpp` 用 `IterativeSplineParameterization::computeTimeStamps` 安排时间。
- 在 `src/fuel_cap_task/arm_execution.py` 中，`_prepare_single_execution` 调用 `validate_trajectory`，用 `BPoly.from_derivatives` 根据各段两端的位置、速度和加速度重建五次曲线。`spline_bounds` 再把它转成 `PPoly`，逐段求极值。
- 除了检查两端，还要找段内的极值。要找速度峰值，就看加速度为零的时刻。要找加速度峰值，就看加速度的变化率（jerk）为零的时刻。把落在这一段内的候选值和两端的值一起比较。整机是否碰撞还要结合几何模型另查。

现在这段程序发现超限就报错，停止准备轨迹。历史上的三次放慢都发生在发送之前，JTC 本身没有在运行中反复调整这条轨迹的时长。

</details>

<a id="result"></a>

## 4. 关节比目标少转了 0.002 rad，要不要停？

回到开头的单关节例子，选最容易心算的匀速运动。关节应该在 100 ms 时到达 0.050 rad。假设 40 ms 时目标角是 0.020 rad，反馈显示只到了 0.018 rad，相差 0.002 rad。

要判断这点误差能不能接受，得看当初怎么约定的。发送轨迹时，可以通过 `FollowJointTrajectory` 这个 Action 把要求一起交给 JTC。允许的误差范围叫作**容差**。

下面只看位置，用一组假设的反馈来举例。途中允许差 0.003 rad，到终点时要求更准些，最多差 0.001 rad。如果 100 ms 时还差一点，就多给 40 ms 让关节跟上。

| 经过时间 | 目标角 | 反馈角 | JTC 怎么处理 |
| ---: | ---: | ---: | --- |
| 40 ms | 0.020 rad | 0.018 rad | 差 0.002 rad，在途中允许的范围内，继续走 |
| 100 ms | 0.050 rad | 0.048 rad | 也差 0.002 rad，但现在要按终点要求检查。继续给 0.050 rad，等关节跟上 |
| 120 ms | 0.050 rad | 0.0495 rad | 只差 0.0005 rad，报告成功 |

同样差了 0.002 rad，40 ms 时可以照常往前走，100 ms 时却还不能算成功。到 120 ms 时，关节已经足够接近目标了，JTC 就可以报告成功，不用等满 40 ms。

换两组反馈，看看什么情况下 JTC 会中止执行。

- **途中落后太多。** 假设 40 ms 时只转到了 0.016 rad，和当时的目标角相差 0.004 rad。途中只允许差 0.003 rad，JTC 当场中止，返回 −4。多给的 40 ms 从计划到达时刻才开始算。
- **到了最后还差一点。** 假设从 100 ms 开始，关节一直停在 0.048 rad。即使给足了 40 ms，离终点还是差 0.002 rad。JTC 检查到已经超时而且仍未到位，就会中止，返回 −5。

[在实验台里换一组反馈](trajectory_lab.html#result)，可以逐次看 JTC 的判断。遇到真机报 −4 时，还要留意[上一章那帧迟到的反馈](../03_time_and_clocks/README.md#feedback-rates)。如果 JTC 读到的还是几毫秒前的角度，算出来的误差也可能偏大。

<details>
<summary>三个容差字段怎么填？为什么实验台到 160 ms 才报 −5？</summary>

接口定义见 [FollowJointTrajectory.action][action]。对照上面的例子，`path_tolerance` 是途中允许的位置误差 0.003 rad，`goal_tolerance` 是终点允许的位置误差 0.001 rad，`goal_time_tolerance` 是额外等待的 40 ms。前两项可以按关节名分别填写。

JTC 用[同一次更新里的期望角和反馈角][error]计算位置误差。本例直接用 `desired.positions[i] − actual.positions[i]`。对于允许连续旋转的关节，还要考虑跨过 ±π 时的角度差。

[容差处理函数][tolerance]先读取控制器的默认值，再合并这次请求的设置。误差容差省略或填 0 时沿用默认值，填 −1 表示清除该项。最终大于零的误差阈值才参与检查，任意一个关节超差都可能导致整条轨迹中止。

[这版 JTC 的源码][checks]用 `time_difference > goal_time_tolerance` 判断是否超时。实验台每 20 ms 检查一次，按整数毫秒计算。140 ms 时刚好等了 40 ms，还不满足“大于”。下一轮到 160 ms，已经等了 60 ms，仍未到位，这才返回 −5。实际代码用两个浮点秒数相减，实际更新时刻也会有偏差，日志未必正好落在示例的时刻。

还有两处细节。首次采样即使已经到了终点，也会检查路径容差。合并配置后如果时间宽限为零，这版 JTC 不会因为这项等待超时而中止，应用程序仍然可以有自己的超时检查。

i10 的实际设置见 `config/cap_arm_execution.json` 和 `tools/arm_execution_worker.py`。程序把途中约 1°、终点约 0.1° 的位置容差换成 rad，终点速度容差为 0.001 rad/s。请求里的额外等待时间为 5 s，覆盖控制器配置的 `constraints.goal_time: 3.0`。项目里还有一个[发出停止请求后等确认的 5 s](../03_time_and_clocks/README.md#freshness)，两段等待从不同事件开始计时。

</details>

<a id="terminal"></a>

## 5. 日志里说“已取消”，机械臂还会继续动吗？

有可能。比如机械臂正在执行轨迹 A，你又给同一个 JTC 发了轨迹 B。JTC 接受 B 时会取消还在执行的 A，接下来按 B 给出目标。这个过程叫**抢占**。只看 A 的日志，你会看到“已取消”。再看 B 的日志，就知道机械臂为什么还在动了。

还有一种情况是你主动请求取消 A，也没发新轨迹。JTC 处理取消后，会要求关节保持在当前位置。关节能不能马上停住，还得看机械臂接下来的实际运动。

<details>
<summary>怎么从日志里区分成功、取消、抢占和中止？</summary>

先按目标的唯一编号（UUID）找到它有没有被接受。被拒绝的目标不会进入执行阶段。对于已经接受的目标，把 ROS 2 的 [`status`][status] 和控制器返回的 [`result.error_code`][action] 放在一起看。以下是 Humble JTC 2.52.1 的处理。

| 轨迹 A 发生了什么 | A 的 `status` | A 的 `error_code` |
| --- | --- | --- |
| 成功到达 | `SUCCEEDED = 4` | 0 |
| 客户端主动取消，且取消已生效 | `CANCELED = 5` | 可能为 0，取消回调使用默认结果 |
| 被新轨迹 B 抢占 | `CANCELED = 5` | −1，`error_string` 会说明收到了新目标 |
| 途中误差过大 | `ABORTED = 6` | −4，`PATH_TOLERANCE_VIOLATED` |
| 超过额外等待时间仍未到位 | `ABORTED = 6` | −5，`GOAL_TOLERANCE_VIOLATED` |

所以 `error_code=0` 也可能出现在取消记录里。看到 `status=5` 时，再找同一时段有没有新目标被接受。

如果你点取消时，控制器恰好已经判定成功，迟到的请求也不会改变结果。先查取消应答里列出了哪些目标，再读同一 UUID 的最终结果。源码见[取消与接受新目标][accept]、[抢占][preempt]和[成功或中止后的处理][outcome]。

</details>

<a id="settled"></a>

### 怎样确认机械臂真的停稳了？

想象关节以很快的速度经过目标角。恰好在这一刻读位置，误差可以是零。再过一会儿，它可能已经转过头了。要判断停稳，还得连续看一段时间的实测速度。

对照 i10 的两次记录就能看出差别。[2° 净空试验](../cases/aubo_i10/README.md#clearance)走到了计划终点，也确认了停稳。前面那次[原计划将近九分钟的试验](../cases/aubo_i10/README.md#speed)中途被取消，机械臂最后也停稳了，只是停在半路。所以执行摘要要分开记两个结果，`at_target` 表示是否到位，`stopped_confirmed` 表示是否确认停稳。

<details>
<summary>i10 已经给 JTC 填了速度容差，为什么还要自己检查速度？</summary>

这和接口配置有关。Humble JTC 2.52.1 的 [compute_error_for_joint][error] 在能读取速度、且能写速度或力矩命令时才计算速度误差。i10 虽然能读速度，但只写位置命令。因此，执行程序会另外查看实测速度。

在 `tools/arm_execution_worker.py` 中，程序收到 `status=4` 和 `error_code=0` 后，还会调用 `src/fuel_cap_task/arm_execution_monitor.py` 里的 `settled(at_target=True)`，检查两臂反馈有没有过期、设备运行状态是否正常、右臂各轴是否到位，以及两臂是否停稳。

按当前配置，两臂所有关节的实测速度绝对值都要不超过 0.001 rad/s。右臂还要有至少 3 帧序号不同、连续满足要求的反馈。从驱动收到第一帧到收到最后一帧，用主机单调时钟计算，至少要过 0.2 s。假设三帧分别在 0、10、20 ms 到达，数量够了，时间才过了 20 ms，还得继续观察。中间一旦不满足稳定条件，就重新计数。

执行失败或有人要求停止时，程序停止续发执行许可，尝试取消目标并请求真机停止。它会检查驱动是否已阻止继续发令，再用 `settled(at_target=False)` 确认停稳。这次允许停在半路。如果没能确认，保留 `stop_unknown`。历史慢速试验的摘要记录了 `cancelled`、`at_target=false` 和 `stopped_confirmed=true`，没有记录该目标的 Action 终态码。

</details>

下次看到机械臂走得慢，可以先对照两个角度。**同一时刻，程序希望关节转到哪里？反馈说它转到了哪里？** 如果连目标角都在缓慢变化，就回头看路点时间和插值。如果目标角按计划在变，反馈却一直落后，就先看这帧反馈是什么时候采到的，再判断关节有没有跟上。

这一章假设控制器每 20 ms 准时查一次轨迹。如果计划在 40 ms 开始的那一轮晚了 4 ms，算出的目标角会变吗？下一章用[同一条匀速轨迹](../05_realtime_control/README.md#timing)来比较。

[上一章 · 时间系统与时钟同步](../03_time_and_clocks/README.md) · [专题目录](../README.md) · [下一章 · 实时控制与线程调度](../05_realtime_control/README.md)

[receive]: https://github.com/ros-controls/ros2_controllers/blob/2.52.1/joint_trajectory_controller/src/joint_trajectory_controller.cpp#L1251-L1271
[validate]: https://github.com/ros-controls/ros2_controllers/blob/2.52.1/joint_trajectory_controller/src/joint_trajectory_controller.cpp#L1461-L1594
[accept]: https://github.com/ros-controls/ros2_controllers/blob/2.52.1/joint_trajectory_controller/src/joint_trajectory_controller.cpp#L1273-L1331
[update]: https://github.com/ros-controls/ros2_controllers/blob/2.52.1/joint_trajectory_controller/src/joint_trajectory_controller.cpp#L167-L239
[sample]: https://github.com/ros-controls/ros2_controllers/blob/2.52.1/joint_trajectory_controller/src/trajectory.cpp#L110-L220
[interp]: https://github.com/ros-controls/ros2_controllers/blob/2.52.1/joint_trajectory_controller/src/trajectory.cpp#L222-L365
[checks]: https://github.com/ros-controls/ros2_controllers/blob/2.52.1/joint_trajectory_controller/src/joint_trajectory_controller.cpp#L254-L346
[tolerance]: https://github.com/ros-controls/ros2_controllers/blob/2.52.1/joint_trajectory_controller/include/joint_trajectory_controller/tolerances.hpp#L130-L315
[action]: https://github.com/ros-controls/control_msgs/blob/4.8.0/control_msgs/action/FollowJointTrajectory.action
[status]: https://github.com/ros2/rcl_interfaces/blob/humble/action_msgs/msg/GoalStatus.msg
[preempt]: https://github.com/ros-controls/ros2_controllers/blob/2.52.1/joint_trajectory_controller/src/joint_trajectory_controller.cpp#L1603-L1623
[outcome]: https://github.com/ros-controls/ros2_controllers/blob/2.52.1/joint_trajectory_controller/src/joint_trajectory_controller.cpp#L336-L403
[error]: https://github.com/ros-controls/ros2_controllers/blob/2.52.1/joint_trajectory_controller/src/joint_trajectory_controller.cpp#L138-L165
