// レース記事の新しい表示（layouts/races/reasoning.html）で使う。
// 動かない環境では、2つの AI が縦に並び、着順確認は出ない。
(() => {
  // タブ
  const box = document.querySelector("[data-tabs]");
  if (box) {
    const panels = [...box.querySelectorAll(".tab")];
    const list = document.createElement("div");
    list.setAttribute("role", "tablist");
    list.setAttribute("aria-label", "予想した AI");
    const show = (i) => panels.forEach((panel, j) => {
      panel.hidden = i !== j;
      list.children[j].setAttribute("aria-selected", String(i === j));
      list.children[j].tabIndex = i === j ? 0 : -1;
    });
    panels.forEach((panel, i) => {
      const tab = document.createElement("button");
      tab.type = "button";
      tab.id = `tab-${panel.id}`;
      tab.textContent = panel.dataset.label;
      tab.setAttribute("role", "tab");
      tab.setAttribute("aria-controls", panel.id);
      panel.setAttribute("role", "tabpanel");
      panel.setAttribute("aria-labelledby", tab.id);
      tab.addEventListener("click", () => show(i));
      tab.addEventListener("keydown", (e) => {
        if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
        const next = (i + (e.key === "ArrowRight" ? 1 : panels.length - 1)) % panels.length;
        show(next);
        list.children[next].focus();
      });
      list.append(tab);
    });
    box.prepend(list);
    box.classList.add("ready");
    // …/#claude のように開いたら、そのタブを出す
    const fromHash = () => panels.findIndex((panel) => `#${panel.id}` === location.hash);
    show(Math.max(0, fromHash()));
    addEventListener("hashchange", () => { if (fromHash() >= 0) show(fromHash()); });
  }

  // 着順確認
  const source = document.getElementById("race-data");
  const section = document.getElementById("finish");
  if (!source || !section) return;
  const race = JSON.parse(source.textContent);
  if (!race.field || !race.ais.some((a) => a.tickets.length)) return;

  const pad = (n) => String(n).padStart(2, "0");
  const wins = (kind, combo, top) => {
    const sorted = (n) => top.slice(0, n).sort().join("-");
    switch (kind) {
      case "単勝": return combo === top[0];
      case "複勝": return top.slice(0, race.field >= 8 ? 3 : 2).includes(combo);
      case "ワイド": return combo.split("-").every((no) => top.includes(no));
      case "馬連": return combo === sorted(2);
      case "馬単": return combo === top.slice(0, 2).join("-");
      case "3連複": return combo === sorted(3);
      case "3連単": return combo === top.join("-");
      default: return false;
    }
  };
  // 枠連は枠番が要るので判定しない
  const unreadable = (t) => !t.ok || t.kind === "枠連";

  const host = section.querySelector("[data-finish]");
  const form = document.createElement("div");
  form.className = "finish-form";
  const out = document.createElement("div");
  out.className = "finish-result";
  out.setAttribute("aria-live", "polite");
  // 取り消しや除外があると、頭数より大きい馬番が残る
  const last = Math.max(race.field, ...Object.keys(race.names).map(Number));
  const selects = [1, 2, 3].map((place) => {
    const label = document.createElement("label");
    const select = document.createElement("select");
    select.append(new Option("選ぶ", ""));
    for (let no = 1; no <= last; no++) select.append(new Option(`${no} ${race.names[pad(no)] || ""}`.trim(), pad(no)));
    select.value = race.top[place] || "";
    select.addEventListener("change", draw);
    label.append(`${place}着`, select);
    form.append(label);
    return select;
  });
  host.append(form, out);

  function line(parent, text, className) {
    const p = document.createElement("p");
    p.textContent = text;
    if (className) p.className = className;
    parent.append(p);
  }

  function draw() {
    out.replaceChildren();
    const top = selects.map((s) => s.value);
    if (top.includes("")) return line(out, "1〜3着を選ぶと、それぞれの AI の当たる券種が出ます。");
    if (new Set(top).size < 3) return line(out, "同じ馬が2回選ばれています。");
    race.ais.forEach((a) => {
      const card = document.createElement("div");
      line(card, a.ai, "ai");
      const hits = a.tickets.filter((t) => !unreadable(t)).flatMap((t) => t.combos
        .filter((combo) => wins(t.kind, combo, top))
        .map((combo) => `${t.kind} ${combo.split("-").map(Number).join(/^(馬単|3連単)$/.test(t.kind) ? " → " : " − ")}`));
      const skipped = a.tickets.filter(unreadable).length;
      if (!a.tickets.length) line(card, "買い目は未掲載");
      else if (hits.length) hits.forEach((hit) => line(card, hit, "hit"));
      else line(card, "当たる券種なし");
      if (skipped) line(card, `判定できない買い目が${skipped}件`, "skipped");
      out.append(card);
    });
  }
  draw();
  section.hidden = false;
})();
