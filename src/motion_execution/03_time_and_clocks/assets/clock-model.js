// 单位均为 ms。算例按事件生成查询，历史记录只读当前及此前的快照。
(() => {
  const scenarios = {
    example: {back:"50 ms 时回拨 40 ms", normal:"无回拨"},
    history: {"002":"试验 002", "003":"试验 003"}
  };

  function example(back) {
    const steady = [0, 20, 40, 60, 80, 100];
    const wall = t => back && t >= 50 ? t - 40 : t;
    // 墙钟上的绝对截止时刻为 0、20、40、60…，回拨后要额外等 40 ms。
    const wakes = steady.map(t => back && t >= 60 ? t + 40 : t).filter(t => t <= 100);
    const lanes = [
      {name:"墙钟等待 · 墙钟查询", points:wakes.map(t => [t, wall(t)])},
      {name:"单调等待 · 墙钟查询", points:steady.map(t => [t, wall(t)])},
      {name:"单调等待 · 执行钟查询", points:steady.map(t => [t, t])}
    ];
    const steps = back ? [0, 20, 40, 50, 60, 80, 100] : steady;
    function describe(t) {
      if (!back) return ["三排同步更新", "等待与查询的两只钟走得一样快。每隔 20 ms，三排都前进 20 ms，对应目标角增加 0.010 rad。"];
      if (t < 50) return ["先看 40 ms 的目标", "三排都从零开始。到 40 ms 时，目标角为 0.020 rad。下一轮原定在 60 ms，注意看哪一排会错过它。"];
      if (t < 60) return ["墙钟退回到 10 ms", "相对起点的墙钟读数从 50 ms 跳到 10 ms。此刻没有查询，三排仍保留上一轮的结果。"];
      if (t < 80) return ["醒来和取点分开看", "上排还在等。中排醒了，却查到 20 ms，比上一轮还早。下排按时查到 60 ms，对应 0.030 rad。"];
      if (t < 100) return ["墙钟刚追上旧读数", "中排又查到 40 ms。上排仍未等到墙钟的 60 ms，下排已更新到 80 ms。"];
      return ["等了 60 ms 才更新", "上排从 40 ms 一直等到 100 ms，才查到轨迹的 60 ms。下排已经到达轨迹终点。"];
    }
    return {steps, lanes, describe, metrics(t) {
      return [["墙钟相对起点", wall(t).toFixed(1)+" ms"],["单调经过", t.toFixed(1)+" ms"],
        ["下排最新目标", (Math.floor(t/20)*0.01).toFixed(3)+" rad"]];
    }};
  }

  function history(rows) {
    const steps = rows.map(r => r[0]);
    const back = rows[1][0] - rows[1][1];
    const lanes = ["反馈序号  sequence", "控制计数  cycles"].map((name,i) =>
      ({name, points:rows.map(r => [r[0], r[i+2]])}));
    return {steps, lanes, describe(t,i) {
      if (!i) return ["选定回拨前一帧", "把这一帧的两种接收时间分别归零。向前走一帧，对比墙钟与单调时钟各自走了多久。"];
      if (i === rows.length-1) return ["控制计数恢复，返回 −13", "本帧首次记录请求被忽略。回拨量加 20 ms 约为 "+(back+20).toFixed(3)+" ms，可与驱动的周期字段对照。"];
      if (i === 1) return ["两只钟走向相反", "单调时间增加，墙钟读数却减小。两种增量的差给出回拨量，具体跳变时刻落在这两个抽样点之间。"];
      return ["反馈更新，控制计数停住", "序号增长，控制计数仍为 "+rows[i][3]+"。周期栏留着上一次的值，要到下一轮才能量出这次空白。"];
    }, metrics(t,i) {
      const r = rows[i];
      return [["帧时间差 ΔS",r[0].toFixed(3)+" ms"],["墙钟差 ΔW",r[1].toFixed(3)+" ms"],
        ["首两帧估算回拨",i ? back.toFixed(3)+" ms" : "—"],["周期字段",r[4].toFixed(3)+" ms"]];
    }};
  }

  const data = {back:example(true), normal:example(false)};
  for (const [key, rows] of Object.entries(window.i10ClockTrace)) data[key] = history(rows);
  function sample(key, time) {
    const {steps,lanes,describe,metrics} = data[key];
    const end = steps.at(-1);
    const t = Math.max(0, Math.min(end, time));
    const i = steps.findLastIndex(v => v <= t);
    return {t, end, steps, i, lanes, description:describe(t,i), metrics:metrics(t,i)};
  }
  window.clockModel = {scenarios, sample};
})();
