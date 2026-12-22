// Idioma, links e a rodada de exemplo do topo. Textos em idiomas/*.json; links em projeto.json (raiz do repositório).
const IDIOMAS = ["en", "pt", "es", "de"];
const $ = (id) => document.getElementById(id);
const json = (url) => fetch(url).then((r) => (r.ok ? r.json() : Promise.reject(new Error(`${url}: ${r.status}`))));

const guardado = () => { try { return localStorage.getItem("idioma"); } catch { return null; } };
const guardar = (v) => { try { localStorage.setItem("idioma", v); } catch { /* navegação privada */ } };

const pedidos = [new URLSearchParams(location.search).get("lang"), guardado(), ...(navigator.languages ?? [navigator.language])];
let idioma = pedidos.map((v) => (v ?? "").slice(0, 2).toLowerCase()).find((v) => IDIOMAS.includes(v)) ?? "en";
let textos = {};

// Rodadas inventadas. As dicas são desenhos nossos: bandeira em faixas, carta dourada e posição.
const faixas = (deitada, ...cores) => `<svg viewBox="0 0 30 20">${cores.map((c, i) =>
  deitada ? `<path fill="${c}" d="M0 ${(i * 20) / cores.length}h30v${20 / cores.length}H0z"/>`
          : `<path fill="${c}" d="M${(i * 30) / cores.length} 0h${30 / cores.length}v20H${(i * 30) / cores.length}z"/>`).join("")}</svg>`;
const OURO = '<svg viewBox="0 0 30 40"><path fill="#e8bf4c" d="M3 5l12-4 12 4v26l-12 8-12-8z"/></svg>';
const RODADAS = [
  { veredito: "ACIMA", stat: "PHY", valor: 41, nome: "Vega", ovr: 74, pos: "LW", dicas: [faixas(true, "#111", "#d00", "#fc0"), OURO, "CB"], n: 34 },
  { veredito: "ABAIXO", stat: "PAC", valor: 92, nome: "Rocco", ovr: 88, pos: "RW", dicas: [OURO, faixas(false, "#0a9046", "#fff", "#d22"), "CM"], n: 28 },
  { veredito: "PULAR", stat: "PAS", valor: 81, nome: "Nilo", ovr: 82, pos: "CM", dicas: [faixas(false, "#0b3d9c", "#fff", "#e11d2e"), OURO, "CM"], a: 41, n: 73, pct: 56 },
];
const SETAS = {
  ACIMA: "M32 5 59 34H44v24H20V34H5z", ABAIXO: "M32 59 5 30h15V6h24v24h15z",
  PULAR: "M6 8h12l20 24-20 24H6l20-24zm24 0h12l20 24-20 24H30l20-24z",
};
let vez = 0;

const frase = (chave, valores = {}) => (textos[chave] ?? chave).replace(/\{(\w+)\}/g, (_, k) => valores[k]);

function mostrarRodada() {
  const r = RODADAS[vez];
  document.querySelector(".palco").dataset.veredito = r.veredito;
  $("r-ovr").textContent = r.ovr;
  $("r-pos").textContent = r.pos;
  $("r-nome").textContent = r.nome;
  const stats = { PAC: 71, SHO: 63, PAS: 68, DRI: 72, DEF: 58, PHY: 66, [r.stat]: r.valor };
  $("r-stats").innerHTML = Object.entries(stats).map(([k, v]) => `<div${k === r.stat ? ' class="foco"' : ""}><dt>${k}</dt><dd>${v}</dd></div>`).join("");
  $("r-dicas").innerHTML = r.dicas.map((d) => `<span>${d}</span>`).join("");
  $("r-pergunta").innerHTML = `WILL THE NEXT <em>${r.stat}</em> BE HIGHER OR LOWER?`;      // como o jogo escreve, em qualquer idioma
  $("r-seta").setAttribute("d", SETAS[r.veredito]);
  $("r-palavra").textContent = frase(`palavra.${r.veredito}`);
  $("r-frase").textContent = frase(`demo.${r.veredito}`, r);
  $("r-pct").textContent = r.pct ? `↑ ${r.pct}%` : "";
}

function ligarLinks(p) {
  const repo = `https://github.com/${p.REPO}`;
  const formulario = p.BUG_FORM_URL.replace("{version}", "").replace("{os}", "").replace("{language}", encodeURIComponent(idioma));
  const links = {
    baixar: `${repo}/releases/latest/download/HiLo-Helper-Setup.exe`,
    cafe: p.BMC_URL, codigo: repo, formulario, mudancas: `${repo}/blob/main/CHANGELOG.md`,
    bug: `${repo}/issues/new?template=bug_${idioma}.yml&title=${encodeURIComponent("[Bug] ")}`,
  };
  for (const a of document.querySelectorAll("[data-link]")) {
    a.href = links[a.dataset.link];
    a.hidden = !links[a.dataset.link];
  }
}

const projeto = json("projeto.json");
async function usar(novo) {
  textos = await json(`idiomas/${novo}.json`);
  idioma = novo;
  document.documentElement.lang = novo;
  document.title = frase("pagina.titulo");
  document.querySelector('meta[name="description"]').content = frase("pagina.descricao");
  for (const el of document.querySelectorAll("[data-t]")) el.textContent = frase(el.dataset.t);
  $("idioma").value = novo;
  mostrarRodada();
  ligarLinks(await projeto);
}

$("idioma").addEventListener("change", (e) => { guardar(e.target.value); usar(e.target.value); });
$("proxima").addEventListener("click", () => { vez = (vez + 1) % RODADAS.length; mostrarRodada(); });
usar(idioma).finally(() => document.documentElement.classList.remove("carregando"));
