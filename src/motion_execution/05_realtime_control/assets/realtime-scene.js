(() => {
  const ink = "#edf6f4", dim = "#aac4c1", green = "#72e1c4", red = "#ff9b88", gold = "#ffd081";
  const legends = {
    period: [
      ["计划开始", gold, "金色小竖线每隔 20 ms 出现一次。金色横条表示到点后还没开始的时间。"],
      ["实际工作", green, "从实际开始到写完共 5 ms。对比相邻绿条的起点，就能看出开始间隔有没有变化。"],
      ["截止时刻", red, "红色虚线在每轮计划开始后的第 8 ms。越过它的那部分工作会标成红色。"]
    ],
    timing: [
      ["等待", gold, "等启动发生在本轮取时之前，示例中的等锁发生在取时之后。点击两行的名称可跳到各自的起点。"],
      ["读、算、写", green, "按顺序分别用 1、2、2 ms。算完才有新目标角，写完才知道最终的响应时间。"],
      ["截止时刻", red, "本轮计划从 40 ms 开始，8 ms 后到期。无论哪一步出现了等待，期限都保持在 48 ms。"]
    ]
  };

  function render(root, state) {
    const width = Math.max(260, root.clientWidth);
    const small = width < 440;
    const left = small ? 48 : 72, right = width - (small ? 22 : 36);
    const period = state.chapter === "period";
    const n = period ? 4 : 5;
    const step = (small ? 196 : 244) / n;
    const base = 28 + step * n;
    const x = at => left + (at - state.first) / (state.end - state.first) * (right - left);
    const parts = [];
    function label(px, py, text, color = dim, anchor = "middle") {
      parts.push(`<text x="${px}" y="${py}" fill="${color}" text-anchor="${anchor}">${text}</text>`);
    }
    function line(at, top, end, color, dash = "none", size = 1) {
      parts.push(`<path d="M${x(at)} ${top}V${end}" stroke="${color}" stroke-dasharray="${dash}" stroke-width="${size}"/>`);
    }
    function bar(start, end, y, color) {
      if (end <= start) return;
      const filled = Math.max(start, Math.min(end, state.t));
      parts.push(`<rect x="${x(start)}" y="${y - 7}" width="${x(end) - x(start)}" height="14" fill="${color}" fill-opacity=".2" stroke="${color}" stroke-opacity=".75"/>`);
      if (filled > start) parts.push(`<rect x="${x(start)}" y="${y - 7}" width="${x(filled) - x(start)}" height="14" fill="${color}"/>`);
    }
    label(2, 15, period ? "轮次" : "阶段", dim, "start");
    label((left + right) / 2, 15, "轨迹开始后的时间 / ms");
    const tick = period ? 10000 : 2000;
    for (let at = state.first; at <= state.end; at += tick) {
      line(at, 28, base, "#38595a", "3 4");
      label(x(at), base + 21, at / 1000);
    }
    for (let i = 0; i < n; i++) {
      const y = 28 + (i + 0.5) * step;
      parts.push(`<path d="M${left} ${y}H${right}" stroke="#38595a"/>`);
      if (period) {
        const {plan, start, finish, deadline} = state.cycles[i];
        label(2, y + 5, "第 " + (i + 1) + " 轮", i === state.index ? ink : dim, "start");
        bar(plan, start, y, gold);
        bar(start, Math.min(deadline, finish), y, green);
        bar(deadline, finish, y, red);
        line(plan, y - 13, y + 13, gold, "none", 2);
        line(deadline, y - 17, y + 17, red, "4 3", 2);
      } else {
        const [name, start, end] = state.rows[i];
        label(2, y + 5, name, end === start ? dim : ink, "start");
        bar(start, Math.min(end, state.deadline), y, i < 2 ? gold : green);
        bar(state.deadline, end, y, red);
        if (start === end) label(x(start) + 18, y - 5, "0 ms");
      }
    }
    if (!period) line(state.deadline, 28, base, red, "5 4", 2);
    line(state.t, 25, base, ink);
    parts.push(`<circle cx="${x(state.t)}" cy="25" r="3" fill="${ink}"/>`);
    const desc = period ? "各轮的计划开始、实际工作与截止时刻" : "第三轮的等待和读算写时长";
    root.innerHTML = `<svg role="img" aria-label="${desc}" viewBox="0 0 ${width} ${base + 29}">${parts.join("")}</svg>`;
    return (px, py) => {
      const row = Math.floor((py - 28) / step);
      if (px < left && row >= 0 && row < n) {
        return period ? state.cycles[row].finish : state.rows[row][1];
      }
      return state.first + (px - left) / (right - left) * (state.end - state.first);
    };
  }
  window.realtimeScene = {render, legends};
})();
