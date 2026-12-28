(() => {
  const trace = window.i10BufferTrace;
  // 前两节用整数微秒。对照日志没有时间戳，最后一节用演示毫秒。
  const chapters = {
    servo: {
      heading: "一次调用，三帧状态", source: "", steps: [0, 2000, 4000, 12000, 22000],
      rate: 2, scale: "1× 慢放 500 倍，演示 1 秒对应主机 2 ms",
      tip: "点首行回到请求起点，点其余各行跳到接收时刻。切换结果保留当前时间。"
    },
    buffer: {
      heading: "69 次追加，哪一步失败？", source: "i10 · 历史记录",
      steps: [trace.alloc.at, ...trace.appendTimes, trace.evaluate.at],
      rate: 20, scale: "1× 慢放 50 倍，演示 1 秒对应主机 20 ms",
      tip: "点击方格跳到某一批，点击下方流程查看分配、上传和求值的结果。"
    },
    compare: {
      heading: "换一组限制，会改变哪一步？", source: "i10 · 按步骤",
      steps: [0, 1600, 3200, 4800, 6400, 8000],
      rate: 1, scale: "1× 每步演示 1.6 秒，未记录实际耗时",
      tip: "点击任意一行查看当时的结果。两组并排展示，未对齐实际时钟。"
    }
  };

  function servo(t, index, option) {
    const full = option === "full";
    const code = full ? 2 : 0;
    const messages = [
      [0, 1000, "servoJoint · 0.010 rad", "request"],
      [500, 2000, "RTDE · 2 ms", "feedback"],
      [3000, 4000, "RPC 应答 · 4 ms", "response"],
      [11000, 12000, "RTDE · 12 ms", "feedback"],
      [21000, 22000, "RTDE · 22 ms", "feedback"]
    ];
    const notes = [
      ["请求已发出", "上位机请求第六轴走到 0.010 rad。等待本次 RPC 应答时，RTDE 仍可独立推送状态。"],
      ["先收到的是状态", "目标和实测仍是 0.0090 rad。这帧不带本次 RPC 的请求号，不能用它判断请求成败。"],
      full ? ["控制柜报告队列满", "方法返回 2，这条指令未被接受。示例停止发点，继续观察状态。"] :
        ["调用成功，实测还没更新", "方法返回 0。最新一帧仍来自 2 ms，返回码没有给出新的关节角。"],
      full ? ["反馈仍可继续到达", "示例中控制柜目标没有变化。状态流继续更新，不能代替对这次请求的判断。"] :
        ["实测还差 0.0004 rad", "控制柜报告的目标角已经变了。用同一帧中的目标角减实际角，得到当前的位置偏差。"],
      full ? ["没有观察到新目标", "本例中后续两帧都保持原值。真实队列里可能还有旧任务，不能从拒绝新请求推断已经停稳。"] :
        ["这一帧位置吻合", "还要看其余关节、速度和持续时长。经过目标和停在目标上，单帧位置可能相同。"]
    ];
    const frame = t >= 22000 ? 22 : t >= 12000 ? 12 : t >= 2000 ? 2 : 0;
    const updated = !full && frame >= 12;
    return {
      messages, full, phase: "示意 · 第六轴", note: notes[index],
      metrics: [
        ["本次返回码", t < 4000 ? "等待中" : code],
        ["最近接收", frame ? frame + " ms" : "—"],
        ["柜内目标", !frame ? "—" : updated ? "0.0100 rad" : "0.0090 rad"],
        ["实际角度", !frame ? "—" : !updated ? "0.0090 rad" : frame === 12 ? "0.0096 rad" : "0.0100 rad"]
      ]
    };
  }

  function buffer(t, index) {
    const count = Math.min(index, trace.appendTimes.length);
    const points = Math.min(10 * count, 682);
    const failed = t >= trace.evaluate.at;
    let note = ["已分配缓存", "以分配成功的记录为时间零点。接下来每个格子代表一次追加调用的返回记录。"];
    if (count > 0) note = ["追加成功", "每个满批装 10 点。格子表示控制柜收下了这些数据，轨迹尚未求值。"];
    if (count === 68) note = ["还差最后两点", "68 个满批共 680 点。下一批只要追加 2 点就能装完这份输入。"];
    if (count === 69) note = ["682 点全部追加", "轨迹覆盖 681 个 20 ms 间隔，共 13.62 s。现在还得由控制柜求值。"];
    if (failed) note = ["停在求值阶段", "pathBufferEval 返回 −5，参数无效。没有进入运动请求。切换到求值对照，查看后来两次试验。"];
    return {
      count, points, failed, phase: failed ? "求值" : count ? "第 " + count + " 批" : "分配", note,
      metrics: [
        ["已追加批数", count + " / 69"], ["推算点数", points + " / 682"],
        ["最近一次返回码", failed ? trace.evaluate.rc : count ? trace.appendCode : trace.alloc.rc],
        ["执行请求", "未发出"]
      ]
    };
  }

  function compare(index) {
    // 按 check.cpp 的分支解释 historical_empty/limits.jsonl 中的 valid。
    const rows = [
      ["限制 a / v", "两者留空", "各 6 项"],
      ["分配", "0", "0"],
      ["追加", "682 点", "682 点"],
      ["求值", "−5", "0"],
      ["有效性查询", "未调用", "true"],
      ["释放", "0", "0"]
    ];
    const notes = [
      ["相同的 682 点", "A 的两个数组都为空。B 的每轴加速度和速度限制分别为 0.174533 rad/s² 和 0.174533 rad/s。"],
      ["两次都分配成功", "两组都是类型 2 缓存，点间隔为 20 ms。分配成功只说明有了存放这些点的空间。"],
      ["两组都完成追加", "对照程序逐批检查返回码。只有每批都成功才继续求值。"],
      ["求值结果首次分开", "A 返回 −5，将跳过查询。B 返回 0，还要等待有效性查询的结果。"],
      ["只有 B 查到了有效", "A 的日志虽然写着 false，但那是变量初值。B 实际调用了 pathBufferValid，得到 true。"],
      ["两次都释放了缓存", "没有调用 movePathBuffer。B 曾经有效，随后已经释放。两次都没有请求执行这段轨迹。"]
    ];
    return {
      rows, phase: rows[index][0], note: notes[index],
      metrics: [
        ["A · 求值", index >= 3 ? "−5" : "—"], ["B · 求值", index >= 3 ? "0" : "—"],
        ["A / B · 查询结果", index >= 4 ? "未查 / true" : "—"], ["执行请求", "均未发出"]
      ]
    };
  }

  function sample(chapter, time, option = "ok") {
    const {steps} = chapters[chapter];
    const end = steps.at(-1);
    const t = Math.min(end, Math.max(0, Math.round(time)));
    const index = steps.findLastIndex(at => at <= t);
    const state = chapter === "servo" ? servo(t, index, option) :
      chapter === "buffer" ? buffer(t, index) : compare(index);
    const clock = chapter === "compare" ? "步骤 " + (index + 1) + " / 6" : (t / 1000).toFixed(3) + " ms";
    return {chapter, t, end, steps, index, clock, ...state};
  }
  window.communicationModel = {chapters, sample};
})();
