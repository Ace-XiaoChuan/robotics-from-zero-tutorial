# 18.2 示教数据的采集、保存与回放

本文行数：281行，预期阅读时长：18分钟

<a id="developer-overview"></a>

## 开发者理解：专家给命令，数据记录完整操作

**学习问题：怎样把专家指导下的一次完整操作，保存成可以检查、回放和用于训练的数据？** 本篇用两关节机械臂做关节到达任务：从 `[0,0] rad` 出发，到达 `[0.5,-0.8] rad` 并稳定停留，关节顺序为 `[shoulder,elbow]`。

**专家是提供参考动作的决策来源，专家动作是它实际发出的命令。** 专家可以是人、规划器或控制规则；本篇使用读取当前关节状态与目标的反馈规则。动作要说明具体数值和接口含义，例如“要求肩关节到达 `0.30 rad`”，才能交给执行器执行；“朝目标走”只表达了意图。

**示教数据记录“在什么情况下，专家发了什么命令，执行后发生了什么”。** 一次转换包含动作前观测 `o_t`、专家动作 `a_t` 和下一观测 `o_(t+1)`。例如 [18.1 的单关节示意](01_observations_actions.md#developer-overview)中，观测为 `[0.20] rad`，命令为 `[0.30] rad`，执行后实际角度为 `[0.24] rad`。BC 用前两者学习“观测 → 命令”，下一观测用于检查实际响应。

**episode 是从一次复位开始，到本次操作结束为止的一段连续交互。** 机器人与环境交互，专家根据观测指导动作，数据记录整个过程。本任务在成功或达到时限时结束；以后由训练好的策略发命令，同样可以形成 episode。

**控制周期是相邻两次控制命令更新之间的时间间隔。** 在本篇中，一个周期从读取当前观测、生成并发出命令开始，保持这条命令执行 0.01 s，再读取下一观测，准备下一次决策。它回答“隔多久根据新状态更新一次命令”；一个 episode 则把这样的周期连续串起来，直到本次操作结束。(本例一个 episode：2.11 秒，共 211 个控制周期。)

~~~text
复位 → 观测 → 专家给命令 → 机器人在环境中执行 → 新观测 → 再决策 → …… → 结束
       └───────── 每个控制周期保存一次转换，整段组成一个 episode ─────────┘
~~~

**本篇每次决策只给一条命令，保持 0.01 s 后重新观测。** 这期间仿真器推进 5 个物理 step，每步 0.002 s，计算同一条命令作用下的运动。它们共同构成一个控制周期；周期结束时机器人可能还没到达命令目标，接下来直接根据新观测更新命令。

<details>
<summary>按需区分：一次给出多条命令、丢弃旧命令剩余部分，属于什么？</summary>

这是后续要讲的**动作分块（action chunking）**：策略一次预测一段动作序列，例如 4 条命令，每条对应一个控制周期。一种执行方式是先执行前 2 条，再用新观测预测新动作块，丢弃旧块尚未执行的 2 条。替换的是后续命令，机械臂无需先停住；也可以选择其他执行方式，详见[总纲的动作分块](README.md#5-动作分块预测范围与执行范围分开)。

这与本篇“保持一条命令，仿真推进 5 个物理 step”是不同的时间层次。episode 可以包含许多次单步决策，也可以包含许多次动作块预测；它描述整次操作从开始到结束的范围。

</details>

**输入与输出：** 提供机械臂模型、初态、目标和采集配置，得到一个保存完整 episode 的 `.npz` 文件，包含观测、动作、响应、时间和配置。回放时恢复初态并执行保存的动作，检查能否重现原来的响应；训练时取观测与专家动作作为输入和标签。

源码见 [demonstrations.py](src/demonstrations.py)。本篇先完成一条 episode 的采集、检查和回放；多初态采集放在后面的可展开查阅区。

## 1. 本轮任务：采集一条，再确认它能回放

**本轮只完成这一组操作。** 运行前先预测：第一条命令会直接等于最终目标吗？执行 0.01 秒后的实际角度会等于这条命令吗？带着预测检查 `first_transition`，再检查回放的 `passed`。

| 项目 | 默认配置与含义 |
| --- | --- |
| 场景 | [arm_scene.xml](../../simulation/mujoco/models/arm_scene.xml)，包含 [planar_arm.xml](../../simulation/mujoco/models/planar_arm.xml) |
| 关节顺序 | 所有二维关节量均按 `[shoulder, elbow]` 排列 |
| 角度与空间 | 角度 rad，角速度 rad/s；关节绕各自 body 的 +z 轴转动，机械臂在世界系水平面内运动 |
| 初态、目标 | `q₀=[0,0] rad`，初速度为零；`g=[0.5,-0.8] rad`，单条 episode 内固定 |
| 观测 `o_t` | `[q肩,q肘,q̇肩,q̇肘,g肩,g肘]`，形状 `[6]`；角度相对各自关节零位 |
| 动作 `a_t` | 两个绝对关节位置目标，形状 `[2]`，单位 rad |
| 专家 | 每个关节的命令相对当前实际角度最多偏移 `0.1 rad`，再按执行器输入范围限幅 |
| 执行器 | position，gear=1，kp=40，kv=8；单个执行器力矩限制 `±8 N·m` |
| 时间 | 物理步长 `0.002 s`；每 5 个物理步更新命令，即控制周期 `0.01 s`、100 Hz |
| 成功 | 两个关节的绝对目标误差均 `≤0.01 rad`，速度绝对值均 `≤0.05 rad/s`，连续采样保持跨度至少 `0.2 s` |
| 时限 | 最多 `6 s` 仿真时间；尚未成功则记录时间截断 |

**`.npz` 是什么？** 它是 NumPy 用来把多个具名数组保存在同一个文件中的格式，读取时可以按 `observations`、`actions` 等名称取出数据，并保留数组的形状与数据类型。本次一个 `.npz` 文件保存一条完整 episode：观测、动作、时间和结束标志分别存成数组，配置则转成 JSON 字符串一并保存。程序采用压缩保存；本轮用下面的 `inspect` 命令查看内容即可。

从仓库根目录运行。当前机器已有仓库外环境，先执行 `source ~/mujoco-env/bin/activate`；依赖为 Python 3.10.12、MuJoCo 3.13.0、NumPy 2.2.6，固定列表见 [requirements.txt](../../simulation/mujoco/requirements.txt)。换机器时使用安装了这组依赖的环境。

~~~bash
python src/machine_learning/18_imitation_learning/src/demonstrations.py collect --output /tmp/il18_02_single
python src/machine_learning/18_imitation_learning/src/demonstrations.py inspect --episode /tmp/il18_02_single/episode_0000.npz
python src/machine_learning/18_imitation_learning/src/demonstrations.py replay --episode /tmp/il18_02_single/episode_0000.npz
~~~

`collect` 执行专家并保存，`inspect` 读取并检查保存的数据，`replay` 从初态重新执行保存的动作并比较响应。三者均无需窗口。程序拒绝覆盖已有 episode；重复采集时换一个输出目录。`/tmp` 是临时存放位置，需要长期保留的数据应放到仓库外的持久目录。

**观察顺序：** 先看 `collect` 的 `transitions`、`end_reason`，确认操作怎样结束；再看 `inspect` 的输入输出维度及第一条转换；最后看 `replay` 的三项误差与 `passed`。本次 agent 的参考结果是 211 条转换、仿真 2.11 秒成功，回放三项最大误差均为零。具体数值与解释见[参考验证结果](#reference-results)。

## 2. 读懂第一条转换与整个文件

以下来自默认配置的实际无窗口仿真，数值显示到小数点后 6 位。这里 t 是决策步编号，`times_s[t]` 才是对应的仿真秒数；运行花费的墙钟时间不参与配对。

| 事件 | 仿真时间 / s | 保存的数值 |
| --- | ---: | --- |
| 动作前观测 `o₀` | 0.000 | `[0, 0, 0, 0, 0.5, -0.8]` |
| 专家发出的 `a₀` | 0.000 | `[0.1, -0.1] rad`，保持到 0.010 s |
| 下一观测 `o₁` | 0.010 | `[0.001685, -0.004469, 0.226132, -0.522484, 0.5, -0.8]` |

第一条命令要求到达 `[0.1,-0.1] rad`，实际只走到约 `[0.001685,-0.004469] rad`。命令通过执行器产生力矩，角度和速度按动力学演化；`a₀` 是 BC 的标签，`o₁` 保存执行后的结果。下一次专家决策就使用这个 `o₁`。

一个 episode 有 N 次动作，便有 N 次转换和 N+1 个边界时刻。默认结果 N=211：

| 文件字段 | 形状 | 一行或一个元素表示什么 |
| --- | --- | --- |
| `observations` | `[N,6]` | 第 t 条动作发出前的 `o_t` |
| `actions` | `[N,2]` | 在区间 `[times_s[t],times_s[t+1])` 内保持的绝对位置命令 |
| `next_observations` | `[N,6]` | 执行第 t 条动作一个控制周期后的 `o_(t+1)` |
| `times_s` | `[N+1]` | 初态时刻及每次动作执行后的仿真时刻，单位 s |
| `terminated` | `[N]`，bool | 本任务成功时，对应的最后一次转换为 true |
| `truncated` | `[N]`，bool | 达到时限且尚未成功时，最后一次转换为 true |
| `metadata_json` | 标量字符串 | JSON 配置；加载后作为 `episode["metadata"]` 字典使用 |

例如第 0 行配对 `observations[0]`、`actions[0]`、`next_observations[0]`，对应时间边界 `times_s[0:2]=[0,0.01] s`。默认 `observations.shape=[211,6]`，`actions.shape=[211,2]`，`times_s.shape=[212]`。

在同一 episode 内，`next_observations[t]` 必须等于 `observations[t+1]`。最后一次动作执行后的观测也完整保存，但它后面没有新的专家动作；构造 BC 样本时不能跨到下一次复位。

## 3. 关键代码：专家为什么使用当前状态与目标？

18.1 的 `target(data.time)` 按时间生成固定轨迹。若训练时只给关节状态和目标，却让标签依赖未提供的轨迹时间，策略需要的信息就可能缺失。本篇专家直接使用观测里的当前角度 `q` 和目标 `g`：

~~~python
def expert_action(observation, max_offset_rad, bounds):
    q, goal = observation[:2], observation[4:6]
    offset = np.clip(goal - q, -max_offset_rad, max_offset_rad)
    return np.clip(q + offset, bounds[:, 0], bounds[:, 1])
~~~

对两个关节逐维计算：先求剩余误差，再把请求偏移限制到 `±0.1 rad`，最后加回当前角度，得到**绝对位置目标**。`bounds` 形状 `[2,2]`，每行分别是一个执行器的输入下限与上限；肩关节为 `[-1.5,1.5] rad`，肘关节为 `[-2,2] rad`。

例如肩关节当前 `q=0.2 rad`、目标 `g=0.8 rad`，则误差为 `0.6 rad`，限幅偏移为 `0.1 rad`，实际发出的动作是 `0.3 rad`。若目标换成 `-0.8 rad`，同一当前角度对应的动作变为 `0.1 rad`。因此目标也要进入观测。

当误差小于 `0.1 rad` 时，命令就直接指向最终目标。例如 `q=0.46 rad`、`g=0.5 rad`，动作是 `0.5 rad`。这解释了第一条命令为什么是 `[0.1,-0.1] rad`，以及后期命令为什么会收敛到最终目标。

**这里限制的是“目标相对当前实际角度的偏移”。** 它没有要求机器人一个周期实际转过 `0.1 rad`，也没有直接限制相邻两条命令之差或实际角速度。采集的运动仍由位置执行器、阻尼、惯量与力矩限制决定。

观测中的角速度在这个专家公式里没有参与动作计算，但用于描述动态状态和判断稳定到位。后续策略以 `[6]` 维观测学习动作时，应明确知道哪些量是专家实际使用的条件。这个反馈控制规则承担本任务的示教专家，数据来源无需是人类遥操作。

## 4. 关键代码：先取快照，再执行并记录响应

`collect_episode()` 中每次循环的核心顺序如下，省略结束判断和列表追加：

~~~python
observation = observe(data, goal)
action = expert_action(observation, config.max_offset_rad, bounds)
apply_action(model, data, action, config.control_stride)
next_observation = observe(data, goal)
now = float(data.time)
~~~

`observe()` 读取两个关节角、两个角速度和目标，构造一个新的 NumPy 数组。这样保存的是当时的数值快照。MuJoCo 的数组可能直接引用内部内存，后续步进会原地更新；直接把视图追加进列表可能使旧记录一起改变。参见 [MuJoCo 3.13 Python 数据访问说明](https://mujoco.readthedocs.io/en/3.13.0/python.html#structs)。

`apply_action()` 把两个动作值写入对应执行器的 `ctrl`，保持命令调用 5 次 `mj_step()`，最后通过 `mj_forward()` 更新派生量。它不把命令写进 `qpos`。直接设置 `qpos/qvel` 只出现在本次初态复位中。

~~~python
for name, value in zip(ACTUATORS, action):
    data.actuator(name).ctrl[0] = value
for _ in range(control_stride):
    mujoco.mj_step(model, data)
mujoco.mj_forward(model, data)
~~~

与 18.1 每个物理步后的 CSV 相比，这里直接在控制周期边界采集 `o_t` 与 `o_(t+1)`，不再需要从 CSV 中寻找动作前后的行。周期内 5 个物理步仍实际发生，保存的是它们两端的状态。

### 到位一次，为什么还不立即结束？

运动中的关节可能快速穿过目标附近。只比较位置误差，会把“经过目标”误认为“稳定到达”。本任务在每个控制周期结束时同时检查：

~~~text
max_j |q_j − g_j| ≤ 0.01 rad
max_j |q̇_j|      ≤ 0.05 rad/s
~~~

j 遍历两个关节。只有两条条件同时满足才开始计时；之后任何一次采样不满足，保持计时就清零。从第一个合格采样到当前采样跨度达到 `0.2 s` 才成功。在 `0.01 s` 周期下，需要至少 21 个连续合格采样点覆盖这个跨度；初态不参与保持计时。这是按采样判断的稳定性，周期内部是否短暂越界没有单独检查。

`terminated` 与 `truncated` 都对应最后一次转换：前者表示本任务成功，后者表示因时限结束。若成功恰好在最后允许周期成立，程序优先记成功。正常结束的文件中，两者仅最后一行有一个为 true。

即使超时也保存最后一次响应，便于分析失败发生在哪里。加载时，程序检查形状、有限数值、时序连续性、动作范围和元数据，并根据实际保存的状态与保持跨度复核成功标志，避免把一个手动改成 true 的字段当作成功证据。

## 5. 保存与回放：怎样知道文件真的有用？

### 除了状态和动作，还保存什么？

`metadata` 保存初始角度、初速度、固定目标、关节顺序、观测字段顺序、动作语义和输入范围；`config` 保存控制步数、专家偏移、误差阈值、保持时长、时限和力矩限制。另存物理步长、Python / NumPy / MuJoCo 版本，以及两个模型 XML 的 SHA-256 摘要。

摘要用于识别模型文件是否改变，模型本身仍来自仓库；需要长期复现实验时，也应保留对应的仓库版本。`episode_id` 是本次采集目录内的编号，多批数据合并时应连同批次路径识别，避免不同目录中的 `episode_0000` 混淆。

`save_episode()` 将数值数组和 JSON 字符串写进压缩 `.npz`；`load_episode()` 使用 `allow_pickle=False` 读取，再把 JSON 解码并校验。这份小型实现直接保留物理单位，没有提前归一化。归一化统计应在 18.3 划分训练集后，只从训练数据计算。

### 回放时执行的是什么？

程序先核对模型摘要与 MuJoCo 版本，再按记录的配置构建模型，恢复初态、零时刻和初始执行器命令。随后顺序取出保存的动作：

~~~python
for index, action in enumerate(episode["actions"]):
    apply_action(model, data, action, config.control_stride)
    actual = observe(data, metadata["goal_rad"])
    expected = episode["next_observations"][index]
    # 比较 actual 的角度、角速度及 data.time 与保存记录的差异
~~~

**回放读取保存的 `actions`，不重新调用专家。** 因而它检查的是“从相同初态执行这一串已保存的请求，能否得到原来的响应”。只读取关节角摆姿势可以显示轨迹，但不能完成这个动力学检查。

比较全程所有控制周期、两个关节上的最大绝对误差。`max_q_error_rad≤1e-9`、`max_qvel_error_rad_s≤1e-9`、`max_time_error_s≤1e-10` 时，`passed=true`。这些是当前确定性仿真的严格一致性阈值；任务成功用的 `0.01 rad` 是另一种用途的阈值。

`source_success` 表示原 episode 是否成功，`passed` 表示回放是否重现原记录。原操作即使超时，仍可以被准确回放；回放通过也没有检验新初态下的策略能力。

本例从新建 `MjData` 与 home 复位开始，恢复初始关节状态和命令就能重走整段操作。若以后从接触过程或有内部状态的执行器中途接续，需要保存完整积分状态等信息。跨 MuJoCo 版本或计算架构也可能出现数值差异，参见 [MuJoCo 3.13 可复现性说明](https://mujoco.readthedocs.io/en/3.13.0/computation/index.html#reproducibility)。

<a id="reference-results"></a>

## 6. agent 参考验证结果与解释

下表与回放对照来自 agent 在 Python 3.10.12 / MuJoCo 3.13.0 / NumPy 2.2.6 环境的实际无窗口运行。使用上方默认配置，模型摘要为 `1c5bbbe95393a6fac34b9c0959134d52b413156615e01623d4b4dfb6f83de3a4`。用户实际提供的单条示教采集、检查与回放输出另在下方说明。

| 条件 | 转换数与仿真时长 | 结束结果 | 最终目标减实际角度 / rad |
| --- | --- | --- | --- |
| 默认单条 | 211，2.11 s | 成功 | `[0.000356,-0.003565]` |
| 仅把时限改为 `0.02 s` | 2，0.02 s | 时间截断 | `[0.495552,-0.790248]` |
| 仅把单个执行器力矩上限改为 `0.01 N·m` | 600，6.00 s | 时间截断 | `[0.060948,-0.186500]` |

默认结果的末态角度为 `[0.499644,-0.796435] rad`，角速度为 `[0.001499,-0.018050] rad/s`。两维误差和速度都在阈值内，并已经满足保持跨度，所以程序在 6 秒前结束。

**用户实际采集核对：** 执行 `collect --output /tmp/il18_02_first` 后，用户提供的输出为 `transitions=211`、`duration_s=2.109999999999989`、`end_reason="success"`，末态与上表默认单条结果一致。这里记录的是仿真时间，`211×0.01 s=2.11 s`；输出的小数尾差来自浮点数表示与累加。6 秒是时限，满足成功条件就提前结束。

**用户实际检查与回放：** `inspect` 的第一条转换与第 2 节数值一致：6 维观测包含零初态及目标，动作是 `[0.1,-0.1] rad`，下一观测对应 0.01 s 后的实际响应。用户报告 `replay` 返回 `passed=true`，表明整段回放的最大角度、角速度与时间误差均在预设容差内。由此完成单条 episode 的采集、查看和回放检查。

**用户短时限对照：** 仅将时限改为 `0.02 s`，用户提供的采集输出为 `transitions=2`、`duration_s=0.020000000000000004`、`end_reason="time_limit"`。两个控制周期用完时限，任务尚未满足成功条件，episode 因时间截断结束。用户随后报告该记录回放的 `source_success=false`、`passed=true`：原任务未成功，保存的动作仍能在容差内重现原来的超时过程。episode 记录整段已发生的交互，操作没有成功也会保存。下文低力矩对照和批量数据的回放结果来自 agent 验证。

低力矩对照中，程序仍然发出了专家命令，但驱动力不足使机器人在 6 秒内未满足条件。与 18.1 的时间专家不同，本篇反馈专家会读取已经改变的实际状态，因此后续动作也会跟着改变；相同的是初态下的第一条动作。

agent 另用 `--episodes 10 --seed 11` 采集，10 条均成功，共 2260 次转换，各条时长为 `1.21～3.71 s`。这是该采样范围内专家生成数据的结果；学习策略尚未训练，这 10 条也不是独立测试集的评估结果。

**用户批量采集核对：** 用户按 `--episodes 10 --seed 11` 采集后报告 `successes=10`，各条 `transitions` 均不同。控制周期仍固定为 `0.01 s`，不同初态与目标改变了到位并稳定所需的时间，因此 episode 长度不同；每条记录仍满足 `duration_s≈transitions×0.01 s`。这是专家生成示教的任务结果，尚未涉及学习策略的评估。

默认、短时限、低力矩以及批量 episode 都重新执行保存动作并比较。回放最大角度、角速度和时间误差均为零。自动检查还覆盖观测错位、非有限数值、修改动作后的偏离、配置缺失、伪造成功标记和模型不匹配等情况：

~~~bash
python src/machine_learning/18_imitation_learning/check_demonstrations.py
~~~

本次 12 项检查通过。完整 `.npz` 保留在仓库外，本文保存配置和少量关键数值。

## 7. 按需扩展：多条示教与失败对照

<details>
<summary>一条已经检查清楚以后，怎样增加初态与目标？</summary>

~~~bash
python src/machine_learning/18_imitation_learning/src/demonstrations.py collect --output /tmp/il18_02_batch --episodes 10 --seed 11
~~~

第 0 条仍使用命令行给定的初态和目标，默认与前文相同。后面 9 条用固定随机种子，逐关节均匀采样初态：肩关节 `[-0.6,0.6] rad`、肘关节 `[-0.8,0.8] rad`；目标分别在 `[-0.9,0.9] rad`、`[-1.2,1.2] rad`。所有初速度为零，每条都重新复位，保存为独立文件。

随机种子控制初态和目标的抽样。在相同程序和环境中可复现这批数据；仅改变种子不会保证轨迹间相互远离。把同一固定初态与目标重复采集很多遍，在这个确定性仿真里也不会增加状态覆盖。

检查重点是各条的初态、目标和长度怎样变化，以及成功数是否等于总条数。将来按完整 episode 划分训练与验证，避免相邻帧同时进入两边；原理回查[模型选择中的机器人数据划分](../04_model_selection/README.md#机器人数据按帧分开为什么可能高估泛化)。不同采集目录的编号需要连同批次保留。

</details>

<details>
<summary>怎样用单因素改动确认超时与执行能力的关系？</summary>

先预测，再任选一个对照；每条命令都以默认初态、目标和其他配置为基准：

~~~bash
python src/machine_learning/18_imitation_learning/src/demonstrations.py collect --output /tmp/il18_02_short --max-seconds 0.02
python src/machine_learning/18_imitation_learning/src/demonstrations.py collect --output /tmp/il18_02_weak --force-limit 0.01
~~~

短时限应只保留两次转换，最后一条 `truncated=true`，仍有完整的下一观测。低力矩对照则用同一控制周期、专家规则和 6 秒时限，只改变可用驱动力。分别用 `inspect` 检查，再用 `replay` 确认失败过程本身也可复现。

失败 episode 可以保留作诊断；后续若要当作 BC 示教，应结合专家动作质量和任务目的决定是否使用。文件格式正确、回放一致、任务成功分别回答不同问题。

</details>

## 补充问答

<details>
<summary>为什么保存下一观测？训练单步 BC 不是只需要观测和动作吗？</summary>

单步 BC 的监督对确实主要取 `observations` 与 `actions`。下一观测能检查执行响应、时序连续性、成功条件和回放误差，也方便后续分析策略走偏后进入什么状态。保留它不表示把执行后的状态作为当前动作预测的输入。

</details>

<details>
<summary>为什么不能只保存 qpos，回放时不断写回去？</summary>

写回 `qpos` 能展示记录中的姿态；本篇要检查的是执行器接收到保存的动作以后，动力学能否产生相同运动。需要先恢复初态，再通过 `ctrl` 与 `mj_step()` 推进，并比较角度和速度。若直接覆盖每一步的状态，就跳过了待检查的执行链。

</details>

<details>
<summary>如果回放误差是零，下一步可以说明什么？</summary>

它说明当前环境下保存的初态、动作时序和执行配置能重现这段记录，为后续训练提供了经过检查的数据入口。下一步 18.3 才会把观测与动作送入网络，核对预测、损失和更新；18.4 再让学习到的策略在预留初态中连续执行。这里还没有学习策略的预测或任务评估结果。

</details>

[上一篇：18.1 从机械臂运动到示教样本](01_observations_actions.md) · [下一篇：18.3 训练低维行为克隆策略](03_behavior_cloning.md) · [本章总纲与实践目录](README.md#practice-outline) · [机械臂操作学习路线](../robot_learning_roadmap.md)
