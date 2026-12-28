# AUBO i10 右臂运动执行案例

本文行数：126行，预期阅读时长：7分钟

以下摘自 2026 年 12 月加油项目的历史记录。路径相对于外部工程 `i10_rh56_refueling_ws/`，用于追溯。读本专题只需要本仓库。日期按试验发生时间，后续取回的控制柜日志另注。

<a id="clearance"></a>

## A · 一次完成的净空试验，12 月 8 日

右臂末端已离开握梁，沿规划轴做约 2° 的非接触动作。整段历史试验关闭了碰撞检查，由现场确认净空。这条记录用于了解软件执行和关节反馈，现场没有测量盖体转角。

| 原始记录中的位置 | 可以核实的事实 |
| --- | --- |
| `segments/diagnostic_2deg/package/trajectory.json` | 42 个六轴路点，末点相对时间 18.233804 s。关节顺序为 shoulder、upperArm、foreArm、wrist1、wrist2、wrist3，各名带 `_joint` 后缀 |
| `segments/diagnostic_2deg/execution/motion/events.jsonl` | 起点衔接预留 2 s，目标已接受，随后记录到位停稳和执行结束 |
| 同目录 `summary.json` | `action_status=4`、`action_error_code=0`、`at_target=true`、`stopped_confirmed=true` |
| `diagnostic_result.json` | 记录到的最大跟踪误差约 0.02204°，执行后独立查询已静止、伺服模式关闭 |

以上路径位于 `artifacts/hardware/servo_startup_clearance_20261208_002/`。[01 教程](../../01_execution_overview/README.md)从这次试验开始。

<details>
<summary>离线回放怎样摘取数据？</summary>

[数据摘录](trace.js)保留两种时间轴，各自从零开始。网页仅用于读日志。

- 全段使用主机事件写入时间 `unix_s`，减去 `goal_intent.unix_s`，以 ms 显示。保留直到 `finished` 的右臂 feedback 记录，取 `controller_target_q_rad[5]` 和 `q_rad[5]`。这是日志观察到的最新一帧，连线帮助读趋势。日志已抽样，无法据此计算实际发令频率。墙钟有跳变时须另查单调时间。
- 启动局部使用两次试验各自的 `monotonic_s` 减去本次 `set_servo_begin` 的时间。成功侧取 A 的 `diagnostic_result.json → startup.events` 至首条指令返回，异常侧取 G 的 `startup_diagnosis.json → startup_trace.events`。同一毫秒内的事件按原精度保序。两条记录各自到末事件冻结，方便对照。
- 轨迹终点、控制柜当前目标与关节实测来自不同字段。回放不补造缺失指令，也不根据单轴差值推断六轴最大跟踪误差。

</details>

<a id="feedback"></a>

## B · 发布计数在增加，状态仍过期

一次试验中，右臂回调空白期间的探针覆盖约 2.905 s，发布完成计数增加 290，执行端在源帧年龄约 3.001 s 时停止。发布调用完成只能说明驱动走到了这一步。还需沿传输、接收、回调和采纳记录继续查。

出处为 `doc/assembly_contract.md` 中的反馈发布探针与接收记录，检索“290次”。[06 · 两段通信的检查点](../../06_industrial_communication/README.md#missing)

<a id="clock"></a>

## C · 两种返回 −13 的停顿，12 月 1 日

| 记录 | 控制周期现象 | 已知原因或缺失证据 |
| --- | --- | --- |
| 原 50 Hz 循环 | 墙钟回拨 2660.937 ms，控制间隔 2680.890 ms。另一次回拨 1566.126 ms，间隔 1586.206 ms | 系统时间等待被延长的机制已离线复现。控制柜退出伺服的瞬间没有直接记录 |
| 换用单调执行时钟之后 | 越过约 1.537 s 的回拨，随后出现 351.009 ms 间隔 | 故障附近没有对应回拨。所记 RPC 耗时 3.939 ms，缺分阶段耗时与唤醒延迟 |

出处为 `artifacts/hardware/servo_clock_diagnosis_20261201_001/timeline_analysis.json` 和 `artifacts/hardware/steady_clock_real_twist_20261201_001/diagnostic_summary.json`。这两类故障都发生在预抓取阶段。

[回放原 50 Hz 循环的两次停顿](../../03_time_and_clocks/clock_lab.html#history) · [跟着 03 复算回拨量](../../03_time_and_clocks/README.md#diagnosis)

<details>
<summary>回放的时间零点、字段和对照试验</summary>

[数据摘录](clock-trace.js)来自 `artifacts/hardware/fastdds_50hz_real_twist_20261201_002/` 和同名尾号 `003` 下的 `pregrasp_execution/events.jsonl`。按各自右臂 `feedback` 抽样，从跨回拨的前一帧（2949、2206）保留到首个 −13 故障帧（3226、2364）。两种接收时间各减去首帧的对应读数，秒转毫秒，另存反馈序号、控制计数和驱动报告的间隔。

横轴是主机的 `received_monotonic_s` 相对值，墙钟来自同帧的 `received_unix_s`。控制计数是反馈到达时观察到的快照。两帧之间没有保存的控制事件无法精确定位。对照程序的最大间隔取自 `timeline_analysis.json` 同目录的 `offline_reproduction.json`。

</details>

<a id="speed"></a>

## D · 上限提高后仍然很慢，12 月 8 日

旧版执行包中，关节速度上限 10°/s、加速度上限 0.5°/s²。原始五次样条峰值加速度约 3.508°/s²。准备程序连续三次把全段时间乘 1.5，将 155.145 s 拉长到 523.613 s，最终样条峰值速度约 0.398°/s。净空试验中途人工取消，记录已确认停稳。这两个时长均来自轨迹文件。后来项目已调整定时方案。

[复算三次时间缩放](../../04_trajectory_execution/README.md#speed) · [查看第六轴第一段的加速度峰值](../../04_trajectory_execution/trajectory_lab.html#stretch)

<details>
<summary>怎样从历史文件复核峰值和停止结果？</summary>

试验目录为 `artifacts/hardware/servo_startup_clearance_180_20261208_003/`。根目录的 `timing_diagnosis.json` 和 README 保存原始定时、每轮复核结果和最终峰值。以下文件在该试验的 `segments/diagnostic_180deg/` 下。

- `package/timed_raw.json` 和 `package/trajectory.json` 各含 4997 个路点，关节顺序同 A。按各自的 `time_from_start_s`、位置、速度和加速度重建分段五次曲线，最终峰值可与 `package/validation.json` 对照。
- [实验台模型](../../04_trajectory_execution/assets/trajectory-model.js)仅摘取原始首段时长、第六轴加速度多项式和全段统计量。以首段经过时间除以段长得到进度 $u$，加速度约为 $-47.4713u^3+76.6506u^2-30.2140u$（°/s²）。图中各倍率由同一曲线换算，未使用编码器读数。
- `execution/motion/summary.json` 记录 `cancelled`、`at_target=false` 和 `stopped_confirmed=true`。这份摘要未列出 Action 终态码。

</details>

<a id="queue"></a>

## E · 规划队列满，12 月 1 日

100 Hz 试验中，从主机记录目标接受到记录失败，事件墙钟相差约 3.728 s。预抓取阶段 `servoJoint` 返回 2，项目记录为 `AUBO_QUEUE_FULL`。后续 50 Hz 试验的 −13 表示请求被忽略。仅凭后一次错误码无法判断先前队列满的原因。

出处为 `artifacts/hardware/fastdds_real_twist_20261201_003/` 下的 `diagnostic_summary.json` 和 `pregrasp_execution/events.jsonl`。时间差取 `failure.unix_s − goal_accepted.unix_s`。[06 · 队列与调用间隔](../../06_industrial_communication/README.md#servo)

<a id="buffer"></a>

## F · 上传完成，求值失败，12 月 16 日

69 次 `pathBufferAppend` 成功，随后 `pathBufferEval` 返回 −5，未进入 `movePathBuffer`。12 月 24 日对同一份 682 点历史输入做了求值对照。速度与加速度数组都留空时返回 −5，显式给出六轴限制时返回 0、缓存有效。对照到求值为止。

出处为 `artifacts/hardware/taught_twist_single_view_20261216_001/segments/twist_50deg_accel10_001/execution/motion/events.jsonl` 及 `artifacts/hardware/buffer_eval_20261224_001/` 下的 `historical_empty.jsonl`、`historical_limits.jsonl`。

[逐批回放 69 次追加](../../06_industrial_communication/communication_lab.html#buffer) · [对照两组求值结果](../../06_industrial_communication/communication_lab.html#compare) · [06 · 判断是否执行](../../06_industrial_communication/README.md#comparison)

<details>
<summary>怎样核对两次试验的打点和调用顺序？</summary>

12 月 16 日的[数据摘录](buffer-trace.js)取 `events.jsonl` 中分配、追加和求值的返回码记录，用各自的 `monotonic_s` 减去分配记录的时刻，四舍五入到微秒。同目录 `request.json` 中 `data.points = 682`、`interval_s = 0.020`、`duration_s = 13.62`。各批点数按最多 10 点推算，单条追加日志只记录 API、时刻和返回码。最终状态来自 `result.json`。

12 月 24 日的 `check.cpp` 用类型 2 分配缓存，逐批追加，每批最多 10 点。求值返回 0 才进入有效性轮询。两份 JSONL 没有逐步的耗时，回放按步骤并排比较，未将它们拼接到 16 日的时间轴上。

</details>

<a id="startup"></a>

## G · 进入伺服时触发 30017，12 月 8 日

本例只选有完整调用入口记录的 `trial_180_005`。和 A 的六轴起点相同，接触状态、操作历史和请求参数不同。对照用于定位执行阶段，无法单独确定接触的影响。

<details>
<summary>对照上位机事件与 12 月 24 日取回的控制柜日志</summary>

上位机记录显示，开启伺服的请求返回 0 后约 6.680 ms 收到首个异常反馈。当时尚未调用第一条 `servoJoint`。原始文件为 `artifacts/hardware/taught_capture_20261208T065339Z/segments/trial_180_005/execution/startup_diagnosis.json`。

控制柜的 `Enter servo mode` 与 `Servo step ERROR` 日志相差 0.692 ms，随后报 C30017。两组被比较的目标中，第六轴相差约 76.959°。旧值与约五分钟前上次退出伺服附近的记录吻合，新值接近当前实测。保护停止前后各十帧的关节角在记录精度内没有跳变。

两个间隔的起止事件和时钟均不同，不能相减估算网络时延。记录揭示了比较值，厂商内部为何选用旧值仍待查。控制柜资料位于 `artifacts/hardware/right_log_20261224_001/` 下的 `key_events.txt`、`alarm.txt` 和 `result.json`。

</details>

[返回运动执行专题](../../README.md)
