// Device-independent CSS pixels, derived from the SVG screen CTMs.
const distance = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);
const segments = (points) => points.slice(1).map((b, i) => [points[i], b]);
const center = (r) => ({ x: (r.left + r.right) / 2, y: (r.top + r.bottom) / 2 });
const expand = (r, g) => ({ left: r.left - g, right: r.right + g, top: r.top - g, bottom: r.bottom + g });
const overlaps = (a, b) => a.right > b.left && a.left < b.right && a.bottom > b.top && a.top < b.bottom;
const contains = (r, p) => r.left <= p.x && r.right >= p.x && r.top <= p.y && r.bottom >= p.y;
const corners = (r) => [
  { x: r.left, y: r.top },
  { x: r.right, y: r.top },
  { x: r.right, y: r.bottom },
  { x: r.left, y: r.bottom }
];
const sides = (polygon) => segments([...polygon, polygon[0]]);
const cross = (a, b, p) => (b.x - a.x) * (p.y - a.y) - (b.y - a.y) * (p.x - a.x);
const intersects = ([a, b], [c, d]) =>
  cross(a, b, c) * cross(a, b, d) < 0 && cross(c, d, a) * cross(c, d, b) < 0;
const touches = (r, line) =>
  line.some((p) => contains(r, p)) || sides(corners(r)).some((s) => intersects(s, line));
function gap(p, [a, b]) {
  const x = b.x - a.x,
    y = b.y - a.y;
  const t = Math.max(0, Math.min(1, ((p.x - a.x) * x + (p.y - a.y) * y) / (x * x + y * y || 1)));
  return distance(p, { x: a.x + x * t, y: a.y + y * t });
}
function inTriangle(p, t) {
  const signs = sides(t).map(([a, b]) => cross(a, b, p));
  return signs.every((v) => v >= 0) || signs.every((v) => v <= 0);
}
function marker(edge) {
  const [a, b] = edge.points.slice(-2);
  const x = (b.x - a.x) / distance(a, b),
    y = (b.y - a.y) / distance(a, b);
  return [
    [edge.tip, 0],
    [edge.tip - edge.length, edge.width / 2],
    [edge.tip - edge.length, -edge.width / 2]
  ].map(([u, v]) => ({ x: b.x + x * u - y * v, y: b.y + y * u + x * v }));
}

export function measure({ nodes, labels, edges, stage, card }, expectBadges = false) {
  const defects = [],
    review = [],
    remote = [];
  const selected = nodes.find((n) => n.selected);
  const add = (kind, id, group = defects) => group.push({ kind, id });
  const visible = (p) => contains(stage, p) && !contains(card, p);
  const active = nodes.filter((n) => n.active);
  const badges = labels.filter((l) => l.id.includes(">"));
  const box = (l) => expand(l, l.id.includes(">") ? 0.5 : 0);
  const diskHits = (n, r) =>
    Math.hypot(Math.max(0, r.left - n.x, n.x - r.right), Math.max(0, r.top - n.y, n.y - r.bottom)) < n.r;
  const shownNodes = [];
  for (const [i, a] of nodes.entries()) {
    for (const b of nodes.slice(i + 1)) {
      if (distance(a, b) < a.r + b.r && (a.active || b.active))
        add("portrait-portrait", a.id + " / " + b.id);
    }
  }
  for (const n of active) {
    if (!diskHits(n, stage) && !n.selected) {
      remote.push(n.id);
      continue;
    }
    if (diskHits(n, card)) add("portrait-card", n.id);
    if (!contains(expand(stage, -n.r), n)) add("portrait-clip", n.id);
    if (contains(expand(stage, -n.r), n) && !diskHits(n, card)) {
      shownNodes.push(n);
      if (!labels.some((l) => l.id === n.id)) add("missing-name", n.id);
    }
    if (n.diameter < (n.selected ? 48 : 26) - 0.05) add("small-portrait", n.id, review);
  }
  for (const [i, l] of labels.entries()) {
    const badge = l.id.includes(">");
    const type = badge ? "badge" : "name";
    const r = box(l);
    if (!corners(r).every((p) => contains(stage, p))) add(type + "-clip", l.id);
    if (overlaps(r, card)) add(type + "-card", l.id);
    if (l.font < 11.95) add(type + "-font", l.id, review);
    for (const n of nodes) {
      if (diskHits(n, r)) add(type + "-portrait", l.id + " / " + n.id);
      if (!badge && n.id === l.id && !diskHits({ ...n, r: n.r + 30 }, r)) add("distant-name", n.id, review);
      if (l.leader && gap(n, l.leader.points) < n.r + l.leader.stroke / 2)
        add("leader-portrait", l.id + " / " + n.id);
    }
    for (const other of labels.slice(i + 1)) {
      if (overlaps(r, box(other)))
        add(type + "-" + (other.id.includes(">") ? "badge" : "name"), l.id + " / " + other.id);
    }
    if (l.leader)
      for (const other of labels) {
        if (other !== l && touches(expand(box(other), l.leader.stroke / 2), l.leader.points))
          add("leader-label", l.id + " / " + other.id);
      }
  }
  let longest = 0;
  for (const e of edges) {
    const path = segments(e.points),
      head = marker(e);
    const length = path.reduce((sum, [a, b]) => sum + distance(a, b), 0);
    const direct = distance(e.points[0], e.points.at(-1));
    longest = Math.max(longest, length);
    if (length > 0.85 * Math.min(stage.right - stage.left, stage.bottom - stage.top))
      add("long-edge", e.id, review);
    if (length > 1.5 * direct && length - direct > 25) add("detour", e.id, review);
    const [source, target] = e.id.split(">");
    if (!remote.includes(target) && !head.every(visible)) add("hidden-head", e.id);
    if (!remote.includes(source) && !visible(e.points[0])) add("hidden-start", e.id);
    if (e.stroke < 1.39 || e.width < 6) add("thin-arrow", e.id, review);
    const badge = badges.find((l) => l.id === e.id);
    if (expectBadges && !badge) add("missing-badge", e.id);
    if (badge) {
      const anchor = badge.leader?.points[0] ?? center(badge);
      if (
        path.every((line) => gap(anchor, line) > 1.25) ||
        (badge.leader && !touches(badge, badge.leader.points))
      )
        add("detached-badge", e.id);
      if (badge.leader && distance(...badge.leader.points) > 80) add("long-leader", e.id, review);
    }
    for (const n of nodes) {
      if (path.some((line) => gap(n, line) < n.r + e.stroke / 2))
        add("stroke-portrait", e.id + " / " + n.id);
      if (inTriangle(n, head) || sides(head).some((line) => gap(n, line) < n.r))
        add("head-portrait", e.id + " / " + n.id);
      if (n.id === source || n.id === target) {
        const clearance = distance(n, n.id === source ? e.points[0] : head[0]) - n.r;
        if (clearance > 12 || clearance < 1) add("endpoint-gap", e.id + " / " + n.id, review);
      }
    }
    for (const l of labels) {
      const r = box(l);
      if (sides(head).some((line) => touches(r, line)) || corners(r).some((p) => inTriangle(p, head)))
        add("head-label", e.id + " / " + l.id);
      if (l.id !== e.id && path.some((line) => touches(expand(r, e.stroke / 2), line)))
        add(l.id.includes(">") ? "stroke-badge" : "stroke-name", e.id + " / " + l.id);
    }
  }
  const area = (box) => Math.max(0, box.right - box.left) * Math.max(0, box.bottom - box.top);
  const uncovered = (box) => area(box) - area({
    left: Math.max(box.left, card.left), right: Math.min(box.right, card.right),
    top: Math.max(box.top, card.top), bottom: Math.min(box.bottom, card.bottom)
  });
  const bounds = {
    left: Math.min(...shownNodes.map((n) => n.x - n.r)),
    top: Math.min(...shownNodes.map((n) => n.y - n.r)),
    right: Math.max(...shownNodes.map((n) => n.x + n.r)),
    bottom: Math.max(...shownNodes.map((n) => n.y + n.r))
  };
  const utilization = shownNodes.length
    ? uncovered(bounds) / uncovered(stage)
    : 0;
  let crossings = 0;
  for (const [i, a] of edges.entries())
    for (const b of edges.slice(i + 1))
      if (segments(a.points).some((s) => segments(b.points).some((t) => intersects(s, t))))
        crossings++;
  return {
    crossings,
    utilization: +utilization.toFixed(4),
    visibleHeads: edges.filter((e) => marker(e).every(visible)).length,
    relatedDiameters: shownNodes.filter((n) => !n.selected).map((n) => +n.diameter.toFixed(1)),
    diameter: +selected.diameter.toFixed(1),
    visibleNeighbors: shownNodes.filter((n) => !n.selected).length,
    edges: edges.length,
    badges: badges.length,
    minFont: badges.length ? +Math.min(...badges.map((b) => b.font)).toFixed(2) : null,
    longest: +longest.toFixed(1),
    leaders: badges.filter((l) => l.leader).length,
    remote,
    defects,
    review
  };
}
