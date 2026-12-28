(() => {
  const $ = id => document.getElementById(id);
  const {sample, ms, chapters} = window.realtimeModel;
  const {render, legends} = window.realtimeScene;
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  let chapter, state, hitTest, frame, last, playing = false;

  function pause() {
    playing = false;
    cancelAnimationFrame(frame);
    $("play").textContent = "播放";
  }
  function draw(time) {
    state = sample(chapter, time, $("scenario").value);
    const {t, end, phase, note, metrics} = state;
    $("time").textContent = ms(t);
    $("seek").min = state.first;
    $("seek").max = end;
    $("seek").value = t;
    $("seek").setAttribute("aria-valuetext", ms(t));
    if ($("phase").textContent !== phase) $("phase").textContent = phase;
    $("title").textContent = note[0];
    $("explain").textContent = note[1];
    $("metrics").innerHTML = metrics.map(([k, v]) => `<div><span>${k}</span><b>${v}</b></div>`).join("");
    hitTest = render($("chart"), state);
    $("next").disabled = t === end;
    if (t === end) pause();
  }
  function tick(now) {
    if (!playing) return;
    const elapsed = Math.max(0, now - last);
    if (!reduced.matches || elapsed >= 200) {
      last = now;
      draw(state.t + elapsed * chapters[chapter].rate * Number($("speed").value));
    }
    if (playing) frame = requestAnimationFrame(tick);
  }
  function toggle() {
    if (playing) return pause();
    if (state.t === state.end) draw(state.first);
    playing = true;
    last = performance.now();
    $("play").textContent = "暂停";
    frame = requestAnimationFrame(tick);
  }
  function seek(time) {
    pause();
    draw(time);
  }
  function step(forward) {
    const {steps, t, end} = state;
    seek(forward ? steps.find(at => at > t) ?? end : steps.findLast(at => at < t) ?? 0);
  }
  function openChapter() {
    chapter = location.hash === "#timing" ? "timing" : "period";
    const {heading, options, rate} = chapters[chapter];
    for (const id of Object.keys(chapters)) $(id).setAttribute("aria-pressed", id === chapter);
    $("scenario").replaceChildren(...Object.entries(options).map(([key, name]) => new Option(name, key)));
    $("heading").textContent = heading;
    $("scale").textContent = "1× 慢放 " + 1000 / rate + " 倍，演示 1 秒对应主机 " + rate + " ms";
    $("tip").textContent = (chapter === "period" ? "点击轮次查看这一轮的结果。" : "点击阶段名跳到该阶段的起点。") +
      "切换情形保留时刻。点击时间图跳转，点图例查看解释。左右键逐步查看，空格播放或暂停。";
    $("legend").replaceChildren(...legends[chapter].map(([name, color, text]) => {
      const button = document.createElement("button");
      button.textContent = name;
      button.style.color = color;
      button.onclick = () => {
        for (const item of $("legend").children) item.setAttribute("aria-pressed", item === button);
        $("detail").textContent = text;
      };
      return button;
    }));
    $("legend").firstChild.click();
    seek(0);
  }
  for (const id of Object.keys(chapters)) {
    $(id).onclick = () => {
      history.replaceState(null, "", "#" + id);
      openChapter();
    };
  }
  $("scenario").onchange = () => seek(state.t);
  $("play").onclick = toggle;
  $("replay").onclick = () => { seek(0); toggle(); };
  $("next").onclick = () => step(true);
  $("seek").oninput = () => seek(Number($("seek").value));
  $("chart").onclick = e => {
    const rect = $("chart").getBoundingClientRect();
    seek(hitTest(e.clientX - rect.left, e.clientY - rect.top));
  };
  new ResizeObserver(() => draw(state.t)).observe($("chart"));
  window.addEventListener("hashchange", openChapter);
  document.addEventListener("visibilitychange", () => { if (document.hidden) pause(); });
  document.addEventListener("keydown", e => {
    if (e.altKey || e.ctrlKey || e.metaKey || e.target.closest("select,input,summary,a")) return;
    if (e.code === "Space" && !e.target.closest("button")) {
      e.preventDefault();
      toggle();
    }
    if (["ArrowLeft", "ArrowRight"].includes(e.key)) {
      e.preventDefault();
      step(e.key === "ArrowRight");
    }
  });
  openChapter();
})();
