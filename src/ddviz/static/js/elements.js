// Icons above the figure that choose the elements of the graph
// (`ddviz.server.encoding.ELEMENTS`): points, lines joining them, box plots,
// smoothing lines and the histograms behind the points.
// Each icon toggles its element, and several are drawn one over another.
// An element that cannot be drawn yet shows its icon, which cannot be
// pressed; nor can the last element that can be drawn be turned off. Box
// plots need a categorical X column and a numeric Y column, or numeric Y
// columns alone (`ddviz.server.plan.has_box_pair`), smoothing lines a
// numeric X column (a date or a datetime too) and a numeric Y column
// (`ddviz.server.plan.has_smooth_pair`), and the lines joining the points
// any X column and a numeric Y column (`ddviz.server.plan.has_line_pair`),
// and the histograms an X column and a Y column of any kind
// (`ddviz.server.plan.has_hist_pair`): without them, their icon cannot be
// pressed either. A right click on the smoothing lines' icon opens their menu
// (smoothmenu.js), one on the histograms' icon theirs (histmenu.js), one on the points'
// icon the menu of the size of the markers (shapemenu.js) while a scatter
// plot is drawn, and one on the lines' icon the menu of their width and of
// how they treat the rows of one X (shapemenu.js) while lines are drawn;
// otherwise, nothing opens.

export const ELEMENTS = [
  {
    name: "points",
    label: "点",
    drawn: true,
    svg: '<circle cx="5" cy="12" r="2"/><circle cx="10" cy="6" r="2"/><circle cx="14" cy="13" r="2"/><circle cx="18" cy="5" r="2"/>',
  },
  {
    name: "line",
    label: "線",
    drawn: true,
    needs: "X に数値・日付・日時の列、Y に数値の列を置くと描ける",
    svg: '<path d="M2 17L7 9l5 6 4-10 4 6" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/>',
  },
  {
    name: "box",
    label: "箱ひげ図",
    drawn: true,
    needs: "X にカテゴリの列か何も置かず、Y に数値の列を置くと描ける",
    svg: '<path d="M11 2v4M11 15v5M8 2h6M8 20h6" fill="none" stroke="currentColor" stroke-width="1.5"/><rect x="6" y="6" width="10" height="9" fill="none" stroke="currentColor" stroke-width="1.5"/><path d="M6 10h10" stroke="currentColor" stroke-width="1.5"/>',
  },
  {
    name: "smooth",
    label: "平滑線",
    drawn: true,
    needs: "X と Y に数値の列を置くと描ける",
    svg: '<path d="M2 17C6 17 7 6 11 6s5 9 9 7" fill="none" stroke="currentColor" stroke-width="1.8"/>',
  },
  {
    name: "hist",
    label: "ヒストグラム",
    drawn: true,
    needs: "X と Y に列を置くと描ける",
    svg: '<rect x="2" y="12" width="4" height="8"/><rect x="7" y="5" width="4" height="15"/><rect x="12" y="9" width="4" height="11"/><rect x="17" y="15" width="4" height="5"/>',
  },
];

export class ElementBar {
  // `root` takes the icons; `onChange` gets the chosen elements, in the
  // order of `ELEMENTS`, after each toggle; `onSmoothMenu`, `onPointsMenu`,
  // `onLineMenu` and `onHistMenu` the right click's event on the smoothing
  // lines' icon, on the points' icon, on the lines' icon and on the
  // histograms' icon.
  constructor(root, onChange, onSmoothMenu, onPointsMenu, onLineMenu, onHistMenu) {
    this.chosen = new Set(["points"]);
    // Elements the graph cannot have now, though they can be drawn.
    this.blocked = new Set(["line", "box", "smooth", "hist"]);
    // Width of the lines of the graph drawn, shown in the lines' icon's
    // title; null while no graph with lines is drawn, when the icon has no
    // menu.
    this.lineText = null;
    // How the smoothing lines are fitted, shown in their icon's title.
    this.smoothText = "";
    // How the histograms are drawn, shown in their icon's title.
    this.histText = "";
    // Size of the markers of the graph drawn, shown in the points' icon's
    // title; null while none is drawn, when the icon has no menu.
    this.pointsText = null;
    this.onChange = onChange;
    this.buttons = ELEMENTS.map((element) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "element";
      button.dataset.element = element.name;
      button.innerHTML = `<svg viewBox="0 0 22 22" width="18" height="18" fill="currentColor" aria-hidden="true">${element.svg}</svg>`;
      button.setAttribute("aria-label", element.label);
      button.addEventListener("click", () => this.toggle(element));
      if (element.name === "smooth" || element.name === "hist") {
        const onMenu = element.name === "smooth" ? onSmoothMenu : onHistMenu;
        button.addEventListener("contextmenu", (event) => {
          event.preventDefault();
          if (this.usable(element)) onMenu(event);
        });
      }
      if (element.name === "points") {
        button.addEventListener("contextmenu", (event) => {
          event.preventDefault();
          if (this.pointsMenu()) onPointsMenu(event);
        });
      }
      if (element.name === "line") {
        button.addEventListener("contextmenu", (event) => {
          event.preventDefault();
          if (this.lineMenu()) onLineMenu(event);
        });
      }
      root.append(button);
      return button;
    });
    this.render();
  }

  // Whether `element` can be pressed now.
  usable(element) {
    return element.drawn && !this.blocked.has(element.name);
  }

  // Lets each element of `allowed` (name to whether the graph can have it)
  // be chosen or not. Elements chosen are turned off when they no longer can
  // be, the points turned on when nothing else is left; returns whether the
  // chosen elements changed (`onChange` got them).
  allow(allowed) {
    let changed = false;
    for (const [name, ok] of Object.entries(allowed)) {
      if (ok) this.blocked.delete(name);
      else this.blocked.add(name);
      if (!ok && this.chosen.delete(name)) changed = true;
    }
    if (changed && !ELEMENTS.some((e) => this.usable(e) && this.chosen.has(e.name))) {
      this.chosen.add("points");
    }
    this.render();
    if (changed) this.emit();
    return changed;
  }

  // Returns the chosen and the blocked elements, to go back to with `restore`.
  state() {
    return { chosen: [...this.chosen], blocked: [...this.blocked] };
  }

  // Returns `state()` with its elements sorted, as JSON values for the
  // drawing settings of undo and redo (`history.js`).
  settings() {
    return { chosen: [...this.chosen].sort(), blocked: [...this.blocked].sort() };
  }

  // Goes back to a `state`, without telling `onChange`.
  restore({ chosen, blocked }) {
    this.chosen = new Set(chosen);
    this.blocked = new Set(blocked);
    this.render();
  }

  // Whether the points' icon opens the menu of the markers' size: while a
  // scatter plot (a graph with the points element) is drawn.
  pointsMenu() {
    return this.pointsText !== null && this.chosen.has("points");
  }

  // Whether the lines' icon opens the menu of their width: while a graph
  // with the lines is drawn.
  lineMenu() {
    return this.lineText !== null && this.chosen.has("line") && !this.blocked.has("line");
  }

  // Shows the width of the lines drawn in the lines' icon's title, or null
  // when no graph with lines is drawn.
  setLineText(text) {
    this.lineText = text;
    this.render();
  }

  // Shows the size of the markers drawn in the points' icon's title, or
  // null when no graph is drawn.
  setPointsText(text) {
    this.pointsText = text;
    this.render();
  }

  // Shows how the smoothing lines are fitted in their icon's title.
  setSmoothText(text) {
    this.smoothText = text;
    this.render();
  }

  // Shows how the histograms are drawn in their icon's title.
  setHistText(text) {
    this.histText = text;
    this.render();
  }

  emit() {
    this.onChange(ELEMENTS.map((e) => e.name).filter((name) => this.chosen.has(name)));
  }

  toggle(element) {
    if (!this.usable(element)) return;
    if (this.chosen.has(element.name)) {
      if (!this.othersDrawn(element)) return;
      this.chosen.delete(element.name);
    } else {
      this.chosen.add(element.name);
    }
    this.render();
    this.emit();
  }

  // Whether an element other than `element` that can be drawn is chosen.
  othersDrawn(element) {
    return ELEMENTS.some((e) => e !== element && this.usable(e) && this.chosen.has(e.name));
  }

  // Returns what the title of `element`'s icon tells of its menu: the
  // settings drawn (`text`, or "" for none) and how to open the menu
  // (`menu`, or "" while it has none).
  menuTitle(element) {
    if (element.name === "smooth") return { text: this.smoothText, menu: "。右クリックで方式を選ぶ" };
    if (element.name === "hist") return { text: this.histText, menu: "。右クリックで軸とビンを選ぶ" };
    if (element.name === "points" && this.pointsMenu()) {
      return { text: this.pointsText, menu: "。右クリックで大きさを変える" };
    }
    if (element.name === "line" && this.lineMenu()) return { text: this.lineText, menu: "。右クリックで太さを変える" };
    return { text: "", menu: "" };
  }

  render() {
    ELEMENTS.forEach((element, i) => {
      const button = this.buttons[i];
      const on = this.chosen.has(element.name);
      button.classList.toggle("on", on);
      button.setAttribute("aria-pressed", String(on));
      button.disabled = !this.usable(element);
      const { text, menu } = this.menuTitle(element);
      const label = text ? `${element.label}（${text}）` : element.label;
      button.title = !element.drawn
        ? `${label}（まだ描けない）`
        : this.blocked.has(element.name)
          ? `${label}（${element.needs}）`
          : on && !this.othersDrawn(element)
          ? `${label}（ほかに描く要素がないので外せない）${menu}`
          : `${label}：押して${on ? "外す" : "重ねる"}${menu}`;
    });
  }
}
