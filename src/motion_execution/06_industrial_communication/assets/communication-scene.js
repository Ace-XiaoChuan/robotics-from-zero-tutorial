(() => {
  const ink = "#edf6f4", dim = "#abc2bf", green = "#72e1c4", gold = "#ffd081", red = "#ffa08d";
  const legends = {
    servo: [
      ["请求", gold, "每行是一条消息。向右是主机发起的请求，向左是控制柜发回的应答或状态。行距和箭头长度均为示意。"],
      ["RPC 应答", ink, "应答与请求按 RPC 的 id 对应。收到方法的返回码后，再判断本次调用是否成功。"],
      ["RTDE 反馈", green, "订阅建立后持续推送。读数保留到下一帧到达。队列满时的反馈角度仅为示例。"]
    ],
    buffer: [
      ["追加", green, "每一格对应一条 pathBufferAppend 返回记录，按从左到右、从上到下排列。白框标记最近一批。"],
      ["末批", gold, "最后 2 个点也占一次调用。网格只代表批次，不能用格子的宽度表示运动时长。"],
      ["求值", red, "求值失败时停止推进。未发出运动请求，不能用上传进度推算关节运动进度。"]
    ],
    compare: [
      ["限制参数", gold, "a 是六轴加速度上限，v 是六轴速度上限。改变其中一项的单独效果没有测量。"],
      ["有效性", green, "只有求值成功才进入有效性轮询。表中的 true 是当时的查询结果，释放后不能继续使用该缓存。"],
      ["未调用", red, "A 跳过了有效性查询。两组都只做求值对照，没有运动请求。"]
    ]
  };

  function render(root, state) {
    const w = root.clientWidth, narrow = w < 415;
    const h = narrow ? 255 : 304;
    const svg = [], hits = [];
    function text(x, y, value, color = ink, anchor = "middle") {
      svg.push(`<text x="${x}" y="${y}" text-anchor="${anchor}" fill="${color}">${value}</text>`);
    }
    function box(x, y, width, height, fill, stroke = "none", r = 6) {
      svg.push(`<rect x="${x}" y="${y}" width="${width}" height="${height}" rx="${r}" fill="${fill}" stroke="${stroke}"/>`);
    }
    function hit(x, y, width, height, at) {
      hits.push({x, y, width, height, at});
    }
    if (state.chapter === "servo") {
      const left = narrow ? 33 : 65, right = w - left, step = (h - 37) / 5;
      for (const [x, name] of [[left, "上位机"], [right, "控制柜"]]) {
        box(x - 31, 1, 62, 27, "#284a4a");
        text(x, 20, name);
        svg.push(`<path d="M${x} 29V${h}" stroke="#577574" stroke-dasharray="4 4"/>`);
      }
      state.messages.forEach(([start, end, label, kind], i) => {
        const y = 30 + (i + 0.81) * step;
        const dir = i === 0 ? 1 : -1;
        const from = dir === 1 ? left : right, to = w - from;
        const active = state.t >= start, arrived = state.t >= end;
        const color = !active ? "#547270" : kind === "response" ? (arrived && state.full ? red : ink)
          : kind === "request" ? gold : green;
        text(w / 2, y - 9, label, active ? color : dim);
        svg.push(`<path d="M${from} ${y}H${to}" stroke="${color}" stroke-width="2" stroke-dasharray="${arrived ? "none" : "5 5"}"/>
          <path d="M${to} ${y}l${-dir * 9} -5v10Z" fill="${color}"/>`);
        if (active && !arrived) {
          const x = from + (to - from) * (state.t - start) / (end - start);
          svg.push(`<circle cx="${x}" cy="${y}" r="6" fill="${color}" stroke="#132c2f" stroke-width="2"/>`);
        }
        hit(0, y - step * 0.75, w, step, i === 0 ? start : end);
      });
    } else if (state.chapter === "buffer") {
      const cols = narrow ? 12 : 23, rows = Math.ceil(69 / cols);
      const dx = w / cols, dy = (h - 122) / rows;
      text(2, 18, "pathBufferAppend", dim, "start");
      text(w - 2, 18, state.count + " / 69 批", green, "end");
      for (let i = 0; i < 69; i++) {
        const x = i % cols * dx, y = 33 + Math.floor(i / cols) * dy;
        const done = i < state.count;
        const fill = done ? (i === 68 ? gold : green) : "#2e4b4e";
        box(x + 3, y + 3, dx - 6, dy - 6, fill, i === 68 ? gold : "none", 3);
        if (state.count === i + 1) box(x + 0.5, y + 0.5, dx - 1, dy - 1, "none", ink, 4);
        hit(x, y, dx, dy, state.steps[i + 1]);
      }
      const stages = [
        ["分配", "成功", 0],
        ["追加", state.count === 69 ? "完成" : state.count + " 批", 69],
        ["求值", state.failed ? "返回 −5" : "待求值", 70],
        ["执行", "未请求", 70]
      ];
      stages.forEach(([name, value, index], i) => {
        const dx = w / 4, x = dx * (i + 0.5);
        const color = i < 2 ? green : state.failed && i === 2 ? red : dim;
        box(i * dx + 2, h - 66, dx - 4, 62, "#203d40", i === 2 && state.failed ? red : "none");
        text(x, h - 43, name, dim);
        text(x, h - 18, value, color);
        hit(i * dx, h - 66, dx, 62, state.steps[index]);
      });
    } else {
      const dy = (h - 32) / state.rows.length;
      text(7, 19, "检查点", dim, "start");
      text(w * 0.52, 19, "A · 空数组", gold);
      text(w * 0.84, 19, "B · 六轴限制", green);
      state.rows.forEach(([label, a, b], i) => {
        const y = 31 + dy * i, seen = i <= state.index;
        box(1, y, w - 2, dy - 4, i === state.index ? "#305456" : "#1c373b");
        text(7, y + dy / 2 + 3, label, seen ? ink : dim, "start");
        text(w * 0.52, y + dy / 2 + 3, seen ? a : "—", seen && (i === 3 || i === 4) ? red : ink);
        text(w * 0.84, y + dy / 2 + 3, seen ? b : "—", seen && i === 4 ? green : ink);
        hit(0, y, w, dy, state.steps[i]);
      });
    }
    const name = {servo:"RPC 与状态帧的交错顺序", buffer:"69 批上传进度", compare:"空数组与六轴限制的对照"}[state.chapter];
    root.innerHTML = `<svg role="img" aria-label="${name}" viewBox="0 0 ${w} ${h}">${svg.join("")}</svg>`;
    return (x, y) => hits.find(r => x >= r.x && x < r.x + r.width && y >= r.y && y < r.y + r.height)?.at;
  }
  window.communicationScene = {render, legends};
})();
