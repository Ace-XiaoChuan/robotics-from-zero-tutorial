// 全段用事件写入时间，启动对照用各试验的单调时钟。模型时间均为 ms。
(() => {
  const {frames, events, success, failure} = window.i10Trace;
  const last = (rows, t) => rows.filter(row => row[0] <= t).at(-1);
  const run = [
    [events[0][0], "记录发送意图", "上层准备了一条有 42 个路点的六轴轨迹。此时还没有收到目标接受回执。"],
    [events[1][0], "控制器接下了任务", "Action 已接受。执行程序给起点衔接留了 2 秒，观察第六轴反馈何时开始变化。"],
    [frames[0][0], "看到第一帧记录", "这是发送意图之后日志保存的首帧。控制循环和日志各有自己的节奏。"],
    [frames.find(r => r[0] >= 2100)[0], "比较同一帧的两个角度", "看第六轴的控制柜目标与实测。它们在图上几乎重合，读数能显示更小的差异。"],
    [frames.find(r => r[0] >= 10000)[0], "关节正在跟随", "第六轴在减小。规划的 2° 指末端绕规划轴的角度，六个关节分别运动。"],
    [frames.at(-1)[0], "最后一帧反馈", "实测已经很接近末点。继续看执行程序何时确认到位和停稳。"],
    [events[2][0], "已确认到位和停稳", "执行程序已收到 Action 成功结果，并根据实际反馈完成独立检查。"],
    [events[3][0], "本段执行完成", "右臂完成了这段净空动作。记录中没有盖体转角测量。切到启动对照，看看另一次试验停在哪里。"]
  ];
  const startup = [
    [0, "请求进入伺服", "两次试验从相同的六关节起点出发。各自用主机发起模式切换的时刻作为零点。"],
    [failure[1][0], "下排请求先返回", "函数返回 0。此时只能确认切换请求成功返回，驱动还要查询模式是否就绪。"],
    [success[1][0], "两次请求都返回 0", "两次试验都还没有发出第一条关节指令。观察下一条记录出现在哪一排。"],
    [failure[2][0], "下排收到保护停止", "距请求返回约 6.680 ms。下排记录到此为止，没有进入首条 servoJoint 调用。"],
    [success[2][0], "上排确认模式就绪", "驱动查询到伺服已启用。下一次入口记录只隔 0.0001 ms，两点在图上重合。"],
    [success[3][0], "进入首条伺服调用", "记录已经进入 servoJoint，SDK 还没有返回结果。"],
    [success[4][0], "首条指令返回 0", "上排通过了启动阶段。要知道整段是否成功，还需要查看最终结果和关节状态。"]
  ];
  const chapters = {run, startup};
  function sample(id, t) {
    const steps = chapters[id];
    const end = steps.at(-1)[0];
    const time = Math.min(end, Math.max(0, t));
    const step = last(steps, time);
    return {id, time, end, steps, index:steps.indexOf(step), title:step[1], text:step[2],
      frame:id === "run" ? last(frames, time) : null,
      lanes:id === "startup" ? [last(success, time), last(failure, time)] : []};
  }
  window.executionModel = {sample};
})();
