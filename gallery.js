"use strict";

const $ = id => document.getElementById(id);
const bySerial = new Map(games.flatMap(game => game.discs.map(d => [d.serial, game])));

const query = $("query"), genre = $("genre"), region = $("region"), build = $("build");
const cards = $("cards");
const normal = value => value.normalize("NFD").toLowerCase().replace(/[^a-z0-9]/g, "");
const aliases = {
  sa1: "GTA SA GTASA", vc: "GTA VC GTAVC", iii: "GTA 3 GTA III", lcs: "GTA LCS",
  metal: "MGS3", mgs2: "MGS2", mgs2s: "MGS2", ffx: "FFX FF10 Final Fantasy 10",
  dragon: "DQ8 Dragon Quest 8", god1: "GOW", god: "GOW2 God of War 2",
  p4: "Shin Megami Tensei Persona 4", dds2: "Shin Megami Tensei Digital Devil Saga 2",
  dc2: "Dark Chronicle", nocturne: "SMT3 SMT III SMT Nocturne", p3fes: "P3 FES SMT",
  xeno3: "Xenosaga 3 XS3", izjs: "FFXII FF12 Final Fantasy 12", ffx2: "FF10-2 Final Fantasy 10-2",
  jak: "Jak 1 Jak & Daxter", mssaga: "Gundam", outrun: "Out Run C2C",
  infection: "Dot Hack Part 1 Infection Dot Hack Infection",
  ug1: "NFSU", ug2: "NFSU2", mw: "NFSMW", carbon: "NFSC", re4: "RE4",
  kh: "KH", kh2: "KH2 Kingdom Hearts 2", driv3r: "Driver 3", ratchet: "Ratchet and Clank 3",
  tenkaichi3: "DBZ BT3 DBZBT3", budokai3: "DBZ B3 DBZB3", tekkentag: "TTT", tekken4j: "TK4",
  pain: "WWE HCTP", hp2: "NFSHP2", gh3: "Guitar Hero 3", warrior: "POP WW POPWW",
  panda: "DreamWorks Kung Fu Panda", cortex: "Crash Bandicoot 4", race: "B3T"
};
const builds = {release: "3.1", later: "After 3.1"};
const regions = {US: "USA", EU: "Europe", JP: "Japan", KR: "Korea"};

function matches(game) {
  if (genre.value && genre.value !== game.genre) return [];
  const terms = query.value.split(/\s+/).map(normal).filter(Boolean);
  const titles = [game.title, game.id, aliases[game.id] || "", game.title.replaceAll("&", "and"),
    game.title.replace("Need for Speed", "NFS")].map(normal);
  const versions = build.value ? [build.value] : Object.keys(builds);
  return game.discs.filter(d => {
    if (region.value && d.region !== region.value) return false;
    return versions.some(v => {
      if (!d[v]) return false;
      const fields = [...titles, ...[d.serial, d.edition || "", ...d[v]].map(normal)];
      return terms.every(term => fields.some(field => field.includes(term))) ||
        normal(d.serial).includes(terms.join(""));
    });
  });
}

function card(game, discs) {
  const link = document.createElement("a");
  link.className = "card";
  link.href = "#" + discs[0].serial;
  const title = document.createElement("h3");
  title.textContent = game.title;
  if (discs.length === 1 && ["SCUS-97401", "SCES-50917", "SLES-53825", "SLPS-25815"].includes(discs[0].serial)) {
    title.textContent = discs[0].edition;
  }
  const image = new Image(480, 360);
  image.loading = "lazy";
  image.alt = "";
  image.src = "media/" + game.id + ".webp?v=" + game.scenes[0].id;
  const preview = document.createElement("div");
  preview.className = "preview";
  preview.append(image);
  const info = document.createElement("div");
  info.className = "info";
  const kind = document.createElement("span");
  kind.className = "kind";
  kind.textContent = game.genre;
  const codes = document.createElement("div");
  codes.className = "codes";
  for (const d of discs) {
    const tag = document.createElement("span");
    const later = !d.release || build.value === "later";
    tag.className = later ? "serial later" : "serial";
    tag.innerHTML = '<small>' + d.region + '</small>' + d.serial;
    tag.title = [regions[d.region], d.edition, later ? "After 3.1" : "3.1"].filter(Boolean).join(" · ");
    codes.append(tag);
  }
  if (discs.length > 1) {
    const more = document.createElement("span");
    more.className = "more";
    more.textContent = "+" + (discs.length - 1);
    more.title = discs.slice(1).map(d => d.serial).join(", ");
    codes.append(more);
  }
  const arrow = document.createElement("span");
  arrow.className = "open";
  arrow.innerHTML = '<svg aria-hidden="true"><use href="#right"/></svg>';
  info.append(title, kind, codes);
  link.append(preview, info, arrow);
  return link;
}

function filter() {
  const grid = document.createDocumentFragment();
  let count = 0, serials = 0;
  for (const game of games) {
    const discs = matches(game);
    if (!discs.length) continue;
    grid.append(card(game, discs));
    count++;
    serials += discs.length;
  }
  cards.replaceChildren(grid);
  $("count").textContent = count + (count === 1 ? " game" : " games") + " · " +
    serials + (serials === 1 ? " serial" : " serials");
  $("empty").hidden = count > 0;
  $("reset").hidden = ![query, genre, region, build].some(input => input.value);
}
for (const item of [...new Set(games.map(game => game.genre))].sort()) genre.add(new Option(item, item));
for (const input of [query, genre, region, build]) input.oninput = filter;
$("empty").querySelector("button").onclick = $("reset").onclick = () => {
  query.value = genre.value = region.value = build.value = "";
  filter();
  query.focus();
};
for (const id of ["tiles", "rows"]) {
  $(id).onclick = () => {
    cards.classList.toggle("list", id === "rows");
    $("tiles").setAttribute("aria-pressed", id === "tiles");
    $("rows").setAttribute("aria-pressed", id === "rows");
  };
}
filter();

const details = $("details"), zoom = $("zoom"), guide = $("guide"), kit = $("kit");
let active, sceneIndex, openedHash;
function showScene(n) {
  const scenes = active.scenes;
  sceneIndex = (n + scenes.length) % scenes.length;
  const shot = scenes[sceneIndex];
  const pair = $("screenshots");
  pair.replaceChildren();
  pair.classList.toggle("single", !!shot.panelOnly);
  for (const side of shot.panelOnly ? ["panel"] : ["game", "panel"]) {
    const label = shot.preview ? shot.caption : side === "game" ? "Main screen" : "Second screen";
    const button = document.createElement("button");
    button.setAttribute("aria-label", "Enlarge " + label.toLowerCase());
    const img = new Image();
    img.alt = active.title + " · " + label + (shot.panelOnly ? "" : " · " + shot.caption);
    img.src = "media/" + shot.id + "-" + side + ".webp";
    button.innerHTML = '<span><svg><use href="#expand"/></svg></span>';
    button.firstChild.prepend(label);
    button.prepend(img);
    button.onclick = () => {
      zoom.querySelector("img").src = img.src;
      zoom.querySelector("img").alt = img.alt;
      zoom.showModal();
    };
    pair.append(button);
  }
  $("scene").textContent = (shot.preview ? "" : shot.caption + "  ·  ") + (sceneIndex + 1) + " / " + scenes.length;
  $("scene").parentElement.hidden = scenes.length < 2;
}
$("back").onclick = () => showScene(sceneIndex - 1);
$("forward").onclick = () => showScene(sceneIndex + 1);

function showGame() {
  const selected = location.hash.slice(1).toUpperCase();
  const game = bySerial.get(selected);
  if (zoom.open) zoom.close();
  if (selected === "PANEL-KIT") {
    details.close();
    guide.close();
    kit.showModal();
    kit.scrollTop = 0;
    return;
  }
  kit.close();
  if (!game) {
    details.close();
    return;
  }
  const release = build.value === "release";
  active = {...game, scenes: game.scenes.filter(shot => release ? !shot.later : !shot.legacy)};
  openedHash = location.hash;
  $("category").textContent = game.genre;
  $("name").textContent = game.title;
  $("summary").textContent = game.summary;
  $("discs").replaceChildren();
  const discs = [...game.discs].sort((a, b) => Number(b.serial === selected) - Number(a.serial === selected));
  for (const d of discs) {
    for (const [version, label] of Object.entries(builds)) {
      if (!d[version]) continue;
      const row = document.createElement("div");
      row.className = "disc " + version;
      row.innerHTML = '<span class="serial"><small>' + d.region + '</small>' + d.serial +
        '</span><span>' + (d.edition || regions[d.region]) +
        '</span><code>CRC ' + d[version].join(", ") + '</code><span class="version">' + label + '</span>';
      $("discs").append(row);
    }
  }
  const original = release ? active.scenes.findIndex(s => !s.preview) : 0;
  showScene(Math.max(0, original));
  details.showModal();
  details.scrollTop = 0;
}

for (const dialog of [guide, kit, details, zoom]) {
  dialog.querySelector(".dismiss").onclick = () => dialog.close();
  dialog.addEventListener("click", event => {
    if (event.target === dialog) dialog.close();
  });
}
details.addEventListener("close", () => {
  if (location.hash === openedHash && !details.open) {
    history.replaceState(null, "", location.pathname + location.search);
  }
});
$("help").onclick = () => guide.showModal();
kit.addEventListener("close", () => {
  if (location.hash.toLowerCase() === "#panel-kit" && !kit.open) {
    history.replaceState(null, "", location.pathname + location.search);
  }
});
$("source").href = "https://github.com/ARMSX2/ARMSX2/tree/" + revision;
window.addEventListener("hashchange", showGame);
document.addEventListener("keydown", event => {
  if (event.altKey || event.ctrlKey || event.metaKey || zoom.open || guide.open || kit.open) return;
  if (details.open) {
    if (event.key === "ArrowRight") showScene(sceneIndex + 1);
    if (event.key === "ArrowLeft") showScene(sceneIndex - 1);
  } else if (event.key === "/" && event.target !== query) {
    event.preventDefault();
    query.focus();
  }
});
showGame();
