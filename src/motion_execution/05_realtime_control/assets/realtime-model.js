(() => {
  // 时刻以轨迹起点为零，用整数微秒表示。两个视图共用同一轮的时间模型。
  const ms = us => us / 1000 + " ms";
  const chapters = {
    period: {
      heading: "每轮有 8 ms 的预算", rate: 8,
      options: {jitter: "第三轮晚启动", steady: "每轮准时", fixed: "每轮晚 4 ms"}
    },
    timing: {
      heading: "多出的 4 ms 在哪？", rate: 1,
      options: {late: "晚启动", lock: "读时等锁", normal: "正常"}
    }
  };
  function cycle(plan, late, lock) {
    const start = plan + late;
    const acquired = start + lock;
    const read = acquired + 1000;
    const updated = read + 2000;
    const finish = updated + 2000;
    return {plan, start, acquired, read, updated, finish, deadline: plan + 8000};
  }
  function result(t, c) {
    if (t < c.finish) return t < c.deadline ? "尚未写完" : "已到期，未写完";
    const margin = c.deadline - c.finish;
    return margin < 0 ? "迟 " + ms(-margin) : "余 " + ms(margin);
  }
  const ordered = list => [...new Set(list)].sort((a, b) => a - b);

  function period(t, option) {
    const cycles = [0, 20000, 40000, 60000].map(plan => {
      const late = option === "fixed" || (option === "jitter" && plan === 40000);
      return cycle(plan, late ? 4000 : 0, 0);
    });
    const steps = ordered([...cycles.flatMap(c => [c.plan, c.start, c.finish, c.deadline]), 70000]);
    const index = cycles.findLastIndex(c => c.plan <= t);
    const c = cycles[index];
    const started = cycles.filter(row => t >= row.start);
    const intervals = started.slice(1).map((row, i) => row.start - started[i].start);
    const missed = cycles.filter(row => t >= row.deadline && row.finish > row.deadline).length;
    let note;
    if (t >= cycles[3].finish) {
      note = {
        jitter: ["平均值藏住了抖动", "三个间隔为 20、24、16 ms，平均仍是 20 ms。第三轮写完比截止晚了 1 ms。"],
        fixed: ["没有抖动，仍然迟到", "每轮都晚开始 4 ms，再用 5 ms 写完。间隔始终是 20 ms，四轮却都超出了 8 ms 的预算。"],
        steady: ["每轮都留出 3 ms", "每轮准时开始，用 5 ms 做完。试试每轮都晚 4 ms，比较开始间隔和超时次数。"]
      }[option];
    } else if (t < c.start) {
      note = ["到了计划时刻", "这一轮还没开始，8 ms 的预算已经开始消耗。截止时刻仍是 " + ms(c.deadline) + "。"];
    } else if (t >= c.finish) {
      note = c.finish > c.deadline ? ["本轮迟了 1 ms", "尽管距离下一轮还有 11 ms，这一轮已错过自己的截止时刻。"] :
        ["本轮按时写完", "工作只用了 5 ms，剩下的时间可以等待下一轮。周期决定下一轮何时开始。"];
    } else if (t >= c.deadline) {
      note = ["到了截止时刻", "本轮还在写入。即使下一轮准时开始，也不会改变本轮错过期限的事实。"];
    } else {
      note = c.start > c.plan ? ["留给工作的时间变短了", "实际开始比计划晚 4 ms，只剩 4 ms 就到期限。读、算、写一共需要 5 ms。"] :
        ["开始读、算、写", "从计划开始到红色虚线是 8 ms。从这一轮的计划开始到下一轮的计划开始是 20 ms。"];
    }
    return {
      cycles, steps, note, index, phase: "第 " + (index + 1) + " 轮",
      metrics: [
        ["本轮计划开始", ms(c.plan)], ["本轮实际开始", t >= c.start ? ms(c.start) : "—"],
        ["已观察的开始间隔", intervals.length ? intervals.map(v => v / 1000).join(" / ") + " ms" : "—"],
        ["本轮结果", result(t, c)], ["累计错过期限", missed + " 轮"]
      ]
    };
  }

  function timing(t, option) {
    const c = cycle(40000, option === "late" ? 4000 : 0, option === "lock" ? 4000 : 0);
    const {plan, start, acquired, read, updated, finish, deadline} = c;
    const rows = [
      ["等启动", plan, start], ["等锁", start, acquired], ["读反馈", acquired, read],
      ["算目标", read, updated], ["写入", updated, finish]
    ];
    const steps = ordered([plan, start, acquired, read, updated, deadline, finish, 50000]);
    const angle = (start / 100000 * 0.050).toFixed(3) + " rad";
    let note;
    if (t < start) note = ["还没取到时间", "线程尚未开始。它将在开始时读取时钟，之后把同一时刻传给读、算、写三个阶段。"];
    else if (t < acquired) note = ["取过时间，正在等锁", "本轮已经记下 40 ms。读反馈需要的锁还没拿到，等待不会改变刚才记下的时间。"];
    else if (t < read) note = ["读取反馈缓存", "这一轮查轨迹用的时刻已定为 " + ms(start) + "。先把缓存中的状态复制到状态接口。"];
    else if (t < updated) note = ["按开始时刻插值", "每毫秒前进 0.0005 rad。用本轮记下的 " + ms(start) + " 算目标角，等更新完成后再看结果。"];
    else if (t < finish) note = ["写入 " + angle, "目标已算出。试着在 47 ms 切换两种延迟，看看同一时刻进入写入的命令是否相同。"];
    else note = {
      normal: ["按时完成", "40 ms 开始，45 ms 写完。目标角用 40 ms 算出，距离截止还有 3 ms。"],
      late: ["晚启动，查得更靠后", "44 ms 查到的目标是 0.022 rad。改成读时等锁，写完时刻相同，目标却会改变。"],
      lock: ["先取时间，再等锁", "用 40 ms 算出的目标是 0.020 rad。比晚启动少了 0.002 rad，这是两个参考角的差。"]
    }[option];
    return {
      rows, steps, note, deadline, phase: "第三轮 · " + chapters.timing.options[option],
      metrics: [
        ["查轨迹用的时刻", t >= start ? ms(start) : "—"],
        ["算出的目标角", t >= updated ? angle : "—"],
        ["写完时刻", t >= finish ? ms(finish) : "—"],
        ["响应时间", t >= finish ? ms(finish - plan) : "—"], ["本轮结果", result(t, c)]
      ]
    };
  }

  function sample(chapter, time, option) {
    const first = chapter === "period" ? 0 : 40000;
    const end = chapter === "period" ? 70000 : 50000;
    const t = Math.max(first, Math.min(end, Math.round(time)));
    const view = chapter === "period" ? period : timing;
    return {chapter, first, end, t, ...view(t, option || Object.keys(chapters[chapter].options)[0])};
  }
  window.realtimeModel = {chapters, sample, ms};
})();
