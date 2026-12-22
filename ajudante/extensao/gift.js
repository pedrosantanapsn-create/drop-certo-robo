// VIGIA DE GIFT CARDS — uso pessoal, separado das ofertas do Drop Certo. Vem DESLIGADO (liga na janelinha).
// Deixa um canal do WhatsApp aberto no WhatsApp Web e, quando sai mensagem nova, manda a foto e o texto para a
// função gift-aviso (Supabase), que lê o código e avisa no Telegram. Se o resgate automático estiver ligado,
// tenta o código UMA vez em epicgames.com/redeem. Diante de verificação anti-robô ele para e avisa: não contorna.
// Os termos da Epic proíbem automatizar o uso da conta, por isso o resgate tem uma chave própria.

const GIFT_FUNCAO = SUPABASE + "/functions/v1/gift-aviso";
const GIFT_CANAL_PADRAO = "Suetam";
const EPIC_RESGATE = "https://www.epicgames.com/redeem";
const UM_DIA_MS = 24 * 3600 * 1000;

// ---- Uma coisa de cada vez na aba do WhatsApp (publicar no canal × abrir o canal vigiado) ----
let vezDoWhatsApp = Promise.resolve();
function naVezDoWhatsApp(tarefa) {
  const minha = vezDoWhatsApp.then(tarefa, tarefa);
  vezDoWhatsApp = minha.catch(() => {});
  return minha;
}

async function chamarGift(corpo) {
  const r = await fetch(GIFT_FUNCAO, { method: "POST", headers: await cabecalhos(), body: JSON.stringify(corpo) });
  if (!r.ok) throw new Error("a função gift-aviso respondeu " + r.status);
  return r.json();
}
const avisarGift = (texto, botao) => chamarGift({ acao: "avisar", texto, botao: !!botao });

// Avisos que não podem virar chuva de mensagem: no máximo um de cada tipo por dia
async function avisarUmaVezPorDia(tipo, texto) {
  const { giftAvisos = {} } = await ler(["giftAvisos"]);
  if (Date.now() - (giftAvisos[tipo] || 0) < UM_DIA_MS) return;
  const r = await avisarGift(texto);
  if (r.avisado) { giftAvisos[tipo] = Date.now(); await guardar({ giftAvisos }); }
}

// ---- Roda DENTRO do WhatsApp Web: abre o canal pelo nome exato ----
async function naPaginaAbrirCanal(canal) {
  const esperar = (ms) => new Promise((r) => setTimeout(r, ms));
  const visivel = (el) => { const r = el.getBoundingClientRect(); return r.width > 2 && r.height > 2; };
  const ate = async (fn, limite) => { const fim = Date.now() + limite; while (Date.now() < fim) { const v = fn(); if (v) return v; await esperar(300); } return null; };
  const clicar = (el) => { for (const t of ["pointerdown", "mousedown", "pointerup", "mouseup", "click"]) el.dispatchEvent(new MouseEvent(t, { bubbles: true, cancelable: true, view: window })); };
  const rotulo = (e) => ((e.getAttribute("aria-label") || "") + " " + (e.getAttribute("title") || "") + " " + (e.getAttribute("data-icon") || "")).trim();
  const nome = canal.trim().toLowerCase();
  const aberto = () => { const h = document.querySelector("#main header"); return !!h && [h, ...h.querySelectorAll("*")].some((e) => (e.getAttribute("title") || e.innerText || "").trim().toLowerCase() === nome); };
  if (aberto()) return { ok: true };

  const botaoCanais = () => [...document.querySelectorAll("button, [role='button'], [role='tab'], [data-navbar-item-index]")].filter(visivel).find((b) => /^(canais|channels)\b/i.test(rotulo(b)));
  const pronto = await ate(() => {
    if (document.querySelector('canvas[aria-label*="QR" i], [data-ref] canvas')) return "qr";
    return botaoCanais() ? "ok" : null;
  }, 30000);
  if (pronto === "qr") return { login: true, erro: "o WhatsApp pediu o QR code" };
  if (!pronto) return { erro: "o WhatsApp Web não terminou de carregar" };
  // alguém está escrevendo ou com uma prévia aberta: não atrapalha, tenta na próxima olhada
  if ([...document.querySelectorAll('#main [contenteditable="true"], [role="dialog"] [contenteditable="true"]')].filter(visivel).some((e) => (e.innerText || "").trim())) {
    return { ocupado: true, erro: "há um texto sendo escrito no WhatsApp" };
  }

  const titulo = () => [...document.querySelectorAll("header h1, header [role='heading'], h1")].filter(visivel).some((h) => /^(canais|channels)$/i.test((h.innerText || "").trim()));
  if (!titulo()) { clicar(botaoCanais()); await ate(titulo, 8000); }

  const acharBusca = () => [...document.querySelectorAll('[contenteditable="true"], input[type="text"], input:not([type])')].filter(visivel)
    .find((e) => !e.closest("#main") && /pesquisar|search|buscar/i.test(["aria-label", "placeholder", "aria-placeholder", "title"].map((a) => e.getAttribute(a) || "").join(" ")));
  const escreverBusca = (texto) => {
    const busca = acharBusca();
    if (!busca) return;
    busca.focus();
    if (busca.isContentEditable) {
      document.execCommand("selectAll", false);
      if (texto) document.execCommand("insertText", false, texto); else document.execCommand("delete", false);
    } else {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(busca, texto);
      busca.dispatchEvent(new Event("input", { bubbles: true }));
    }
  };
  const acharItem = () => [...document.querySelectorAll("span[title]")].filter(visivel)
    .find((e) => (e.getAttribute("title") || "").trim().toLowerCase() === nome && !e.closest("#main"));
  let item = await ate(acharItem, 5000);
  let buscou = false;
  if (!item) { buscou = true; escreverBusca(canal); item = await ate(acharItem, 10000); }
  let alvo = item;
  for (let i = 0; i < 6 && alvo && !aberto(); i++) { clicar(alvo); await esperar(700); alvo = alvo.parentElement; }
  if (buscou) escreverBusca("");                    // não deixa a busca suja para a próxima postagem no seu canal
  if (!item) return { naoAchou: true, erro: "não achei o canal \"" + canal + "\": esta conta do WhatsApp precisa seguir o canal" };
  return aberto() ? { ok: true } : { erro: "cliquei no canal \"" + canal + "\" mas ele não abriu" };
}

// ---- Roda DENTRO do WhatsApp Web: fica observando o canal aberto ----
// Só vale o que vier DEPOIS da última mensagem já vista: rolar a conversa para cima não dispara nada.
function naPaginaVigiar(canal, vistosAntes) {
  const anterior = window.__dcGift;
  if (anterior && anterior.canal === canal && anterior.vivo()) return { ok: true, jaEstava: true };
  if (anterior) anterior.parar();

  const esperar = (ms) => new Promise((r) => setTimeout(r, ms));
  const nome = canal.trim().toLowerCase();
  const vistos = new Set(vistosAntes || []);
  let primeiraVez = vistos.size === 0;
  const inicio = Date.now();
  const vivo = () => { try { return !!chrome.runtime.id; } catch (_) { return false; } };   // extensão atualizada: este vigia ficou órfão
  const aberto = () => { const h = document.querySelector("#main header"); return !!h && [h, ...h.querySelectorAll("*")].some((e) => (e.getAttribute("title") || e.innerText || "").trim().toLowerCase() === nome); };
  const linhas = () => [...document.querySelectorAll("#main [data-id]")].filter((e) => !e.parentElement.closest("#main [data-id]"));
  const grande = (img) => img.naturalWidth >= 200 && img.naturalHeight >= 120;
  const fotoDe = (linha, soInteira) => [...linha.querySelectorAll("img")].filter((i) => grande(i) && (!soInteira || i.src.startsWith("blob:")))
    .sort((a, b) => b.naturalWidth - a.naturalWidth)[0];

  async function capturar(linha) {
    const ident = linha.getAttribute("data-id");
    const atual = () => (linha.isConnected ? linha : linhas().find((l) => l.getAttribute("data-id") === ident)) || linha;
    const fim = Date.now() + 20000, semFoto = Date.now() + 3000;
    let foto = null, clicou = false;
    while (Date.now() < fim) {
      foto = fotoDe(atual(), true);
      if (foto) break;
      const temMidia = atual().querySelector("img[src^='blob:'], img[src^='data:'], [data-icon*='download'], [data-icon*='media']");
      if (!temMidia && Date.now() > semFoto) break;
      const baixar = atual().querySelector("[data-icon*='download']");
      if (baixar && !clicou) { clicou = true; (baixar.closest("button, [role='button']") || baixar).click(); }
      await esperar(150);
    }
    foto = foto || fotoDe(atual(), false);
    let imagem = "";
    if (foto) {
      const escala = Math.min(1, 1600 / Math.max(foto.naturalWidth, foto.naturalHeight));
      const tela = document.createElement("canvas");
      tela.width = Math.round(foto.naturalWidth * escala); tela.height = Math.round(foto.naturalHeight * escala);
      tela.getContext("2d").drawImage(foto, 0, 0, tela.width, tela.height);
      try { imagem = tela.toDataURL("image/jpeg", 0.92); } catch (_) { /* foto protegida: vai só o texto */ }
    }
    return { id: ident, texto: (atual().innerText || "").slice(0, 3000), imagem };
  }

  function conferir() {
    if (!vivo()) { parar(); return; }
    if (!aberto()) return;
    const todas = linhas();
    if (!todas.length) return;
    const ids = todas.map((l) => l.getAttribute("data-id"));
    let novas;
    if (primeiraVez) {                               // primeira vez neste canal: o que já estava lá não conta
      if (Date.now() - inicio > 5000) primeiraVez = false;
      novas = [];
    } else {
      const ultima = ids.reduce((u, id, i) => (vistos.has(id) ? i : u), -1);
      novas = ultima >= 0 ? todas.slice(ultima + 1) : todas.slice(-3);
    }
    const marcar = ids.filter((id) => !vistos.has(id));
    if (!marcar.length) return;
    marcar.forEach((id) => vistos.add(id));
    chrome.runtime.sendMessage({ tipo: "giftVistos", ids: marcar }).catch(() => {});
    if (novas.length) novas[novas.length - 1].scrollIntoView({ block: "end" });
    for (const linha of novas) {
      capturar(linha).then((m) => { if (m.texto.trim() || m.imagem) return chrome.runtime.sendMessage({ tipo: "giftMensagem", canal, ...m }); }).catch(() => {});
    }
  }

  let marcado = 0;
  const observador = new MutationObserver(() => { if (!marcado) marcado = setTimeout(() => { marcado = 0; conferir(); }, 120); });
  observador.observe(document.body, { childList: true, subtree: true });
  const relogio = setInterval(conferir, 5000);
  function parar() { observador.disconnect(); clearInterval(relogio); clearTimeout(marcado); if (window.__dcGift === eu) delete window.__dcGift; }
  const eu = { canal, vivo, parar,
               ultimaFoto: async () => { const l = linhas().reverse().find((x) => fotoDe(x, false)); return l ? capturar(l) : null; } };
  window.__dcGift = eu;
  conferir();
  return { ok: true };
}
// ---------------------------------------------------------------------------------------------

async function garantirVigia() {
  const { giftLigado, giftCanal } = await ler(["giftLigado", "giftCanal"]);
  const canal = giftCanal || GIFT_CANAL_PADRAO;
  const abertas = await chrome.tabs.query({ url: "https://web.whatsapp.com/*" });
  let aba = abertas[0];
  if (!giftLigado) {
    if (aba) { try { await chrome.scripting.executeScript({ target: { tabId: aba.id }, func: () => { if (window.__dcGift) window.__dcGift.parar(); } }); } catch (_) { /* aba travada */ } }
    return { erro: "o vigia está desligado" };
  }
  if (!aba) {
    aba = await chrome.tabs.create({ url: WHATSAPP, active: true });
    await esperarCarregar(aba.id, 60000);
  }
  const naAba = async (func, args) => {
    const [r] = await chrome.scripting.executeScript({ target: { tabId: aba.id }, func, args });
    return (r && r.result) || { erro: "o WhatsApp Web não respondeu" };
  };
  let res;
  try {
    res = await naAba(naPaginaAbrirCanal, [canal]);
    if (res.ok) {
      const { giftVistos = {} } = await ler(["giftVistos"]);
      res = await naAba(naPaginaVigiar, [canal, giftVistos[canal] || []]);
    }
  } catch (e) { res = { erro: String(e).slice(0, 160) }; }
  await guardar({ giftEstado: res.ok ? "Vigiando o canal " + canal + " (conferido às " + new Date().toLocaleTimeString("pt-BR") + ")."
                                     : "Vigia parado: " + res.erro + "." });
  if (res.login || res.naoAchou) {
    try { await avisarUmaVezPorDia(res.login ? "whatsapp" : "canal", "🎁 O vigia de gift cards parou: " + res.erro + "."); } catch (_) { /* tenta na próxima olhada */ }
  }
  return Object.assign({ tabId: aba.id }, res);
}
const vigiarNaVez = () => naVezDoWhatsApp(garantirVigia).catch((e) => ({ erro: String(e).slice(0, 160) }));

// ---- Roda DENTRO da página de resgate da Epic. Só olha; clica apenas quando `acao` manda. ----
function naPaginaEpic(acao, codigo, textoAntes) {
  const visivel = (el) => { const r = el.getBoundingClientRect(); return r.width > 2 && r.height > 2 && getComputedStyle(el).visibility !== "hidden"; };
  const rotulo = (e) => (e.innerText || e.value || e.getAttribute("aria-label") || "").trim().replace(/\s+/g, " ");
  const texto = (document.body && document.body.innerText) || "";
  const linhas = texto.split("\n").map((l) => l.trim()).filter(Boolean);
  const botoes = [...document.querySelectorAll("button, [role='button'], input[type='submit'], a")].filter(visivel);
  const verificacao = /just a moment|um momento|attention required/i.test(document.title)
    || [...document.querySelectorAll("iframe")].some((f) => { const r = f.getBoundingClientRect();
      return r.width > 60 && r.height > 60 && visivel(f) && /hcaptcha|arkoselabs|funcaptcha|recaptcha|challenges\.cloudflare|talon/i.test(f.src || ""); });
  if (verificacao) return { estado: "verificacao" };
  if (/\/id\/(login|register)|\/login/i.test(location.pathname) || [...document.querySelectorAll("input[type='password']")].some(visivel)
      || botoes.some((b) => /^(sign in|log in|fazer login|entrar|iniciar sess[ãa]o)$/i.test(rotulo(b)))) return { estado: "login" };

  const campos = [...document.querySelectorAll("input")].filter((i) => visivel(i) && /^(text|tel|)$/i.test(i.getAttribute("type") || "") && !i.closest("header, nav"));
  const dica = (i) => [i.name, i.id, i.placeholder, i.getAttribute("aria-label"), ...[...(i.labels || [])].map((l) => l.innerText)].join(" ");
  const campo = campos.find((i) => /code|c[óo]digo|\bpin\b/i.test(dica(i))) || (campos.length === 1 ? campos[0] : null);
  const enviar = botoes.find((b) => /^(redeem|resgatar)$/i.test(rotulo(b)) && b.tagName !== "A" && !b.closest("header, nav"));

  if (acao === "olhar") return { estado: campo && enviar ? "pronto" : "carregando", texto };
  if (acao === "escrever") {
    if (!campo) return { estado: "semCampo" };
    campo.focus();
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(campo, codigo);
    campo.dispatchEvent(new Event("input", { bubbles: true }));
    campo.dispatchEvent(new Event("change", { bubbles: true }));
    return { estado: campo.value.replace(/[^A-Za-z0-9]/g, "").toUpperCase() === codigo ? "escrito" : "semCampo" };
  }
  if (acao === "enviar") {
    if (!enviar || enviar.disabled || enviar.getAttribute("aria-disabled") === "true") return { estado: "botaoParado" };
    enviar.click();
    return { estado: "enviado" };
  }
  // acao === "resultado": só interessa o que apareceu DEPOIS de enviar (a página tem propaganda e perguntas frequentes)
  const antes = new Set(String(textoAntes || "").split("\n").map((l) => l.trim()));
  const novo = linhas.filter((l) => !antes.has(l)).join("\n").slice(0, 600);
  // Erros primeiro: "could not be redeemed" também contém "redeemed"
  if (/already (been )?(redeemed|used|claimed)|j[áa] (foi )?(resgatad|usad|utilizad)/i.test(novo)) return { estado: "usado", novo };
  if (/territory|region|country|territ[óo]rio|regi[ãa]o|pa[íi]s|currency|moeda/i.test(novo) && /not|n[ãa]o|can't|cannot/i.test(novo)) return { estado: "regiao", novo };
  if (/too many|muitas tentativas|try again later|tente novamente mais tarde/i.test(novo)) return { estado: "limite", novo };
  if (/invalid|not valid|inv[áa]lid|incorrect|incorret|not found|n[ãa]o encontrad|couldn't|could not|unable|n[ãa]o foi poss[íi]vel/i.test(novo)) return { estado: "invalido", novo };
  if (/success|sucesso|has been (redeemed|added)|was (redeemed|added)|foi (resgatado|adicionad)|congratulations|parab[ée]ns/i.test(novo)) return { estado: "resgatado", novo };
  // Confirmações do caminho oficial (ajuda da Epic): "Yes, Continue" (conta certa) e "Redeem now".
  // Aceitar termos ou vincular outra conta fica para a pessoa.
  const confirmar = botoes.find((b) => /^(yes, continue|sim, continuar|redeem now|resgatar agora)$/i.test(rotulo(b)) && !b.disabled);
  if (confirmar) { confirmar.click(); return { estado: "confirmou", novo }; }
  return { estado: "esperando", novo };
}
// ---------------------------------------------------------------------------------------------

async function olharEpic(tabId, acao, codigo, textoAntes) {
  try {
    const [r] = await chrome.scripting.executeScript({ target: { tabId }, func: naPaginaEpic, args: [acao, codigo || "", textoAntes || ""] });
    return (r && r.result) || { estado: "carregando" };
  } catch (_) { return { estado: "carregando" }; }     // a página está trocando de endereço
}

async function abrirEpic() {
  const { giftAbaEpic } = await ler(["giftAbaEpic"]);
  if (giftAbaEpic) { try { await chrome.tabs.remove(giftAbaEpic); } catch (_) { /* já fechada */ } }   // sobra da vez anterior
  const aba = await chrome.tabs.create({ url: EPIC_RESGATE, active: false });
  await guardar({ giftAbaEpic: aba.id });
  const fim = Date.now() + 30000;
  let r = { estado: "carregando" }, seguidas = 0;
  while (Date.now() < fim) {
    await dormir(300);
    r = await olharEpic(aba.id, "olhar");
    if (r.estado === "pronto" && ++seguidas >= 2) break;             // duas olhadas iguais: a página assentou
    if (r.estado === "verificacao" || r.estado === "login") { if (++seguidas >= 4) break; }
    else if (r.estado === "carregando") seguidas = 0;
  }
  return { tabId: aba.id, estado: r.estado, texto: r.texto || "" };
}

const fecharEpic = async (tabId) => { try { await chrome.tabs.remove(tabId); } catch (_) { /* já fechada */ } await chrome.storage.local.remove("giftAbaEpic"); };

// Uma única tentativa por código. A aba só fica aberta quando a pessoa precisa terminar.
async function resgatarNaEpic(codigo, abaPronta) {
  const { giftTentados = [] } = await ler(["giftTentados"]);
  if (giftTentados.includes(codigo)) return { estado: "repetido" };
  await guardar({ giftTentados: [...giftTentados, codigo].slice(-200) });
  const epic = await (abaPronta || abrirEpic());
  if (epic.estado !== "pronto") return { estado: epic.estado === "carregando" ? "naoAbriu" : epic.estado };
  let r = await olharEpic(epic.tabId, "escrever", codigo);
  if (r.estado !== "escrito") return { estado: r.estado === "verificacao" || r.estado === "login" ? r.estado : "naoAbriu" };
  for (let i = 0; i < 10; i++) {                     // o botão pode levar um instante para acender
    await dormir(200);
    r = await olharEpic(epic.tabId, "enviar");
    if (r.estado !== "botaoParado") break;
  }
  if (r.estado !== "enviado") return { estado: r.estado === "verificacao" || r.estado === "login" ? r.estado : "naoAbriu" };
  const fim = Date.now() + 40000;
  let confirmacoes = 0;
  while (Date.now() < fim) {
    await dormir(700);
    r = await olharEpic(epic.tabId, "resultado", "", epic.texto);
    if (r.estado === "confirmou" && ++confirmacoes >= 4) break;
    if (!["confirmou", "esperando", "carregando"].includes(r.estado)) break;
  }
  if (["resgatado", "usado", "invalido", "regiao", "limite"].includes(r.estado)) await fecharEpic(epic.tabId);
  else if (!["verificacao", "login"].includes(r.estado)) r.estado = "semResposta";
  return r;
}

const RESULTADOS_EPIC = {
  resgatado: "✅ Resgatado na sua conta da Epic. Confira o saldo na conta.",
  usado: "❌ O código já tinha sido usado por outra pessoa.",
  invalido: "❌ A Epic não aceitou o código. Pode ser erro de leitura: confira na foto e tente você mesmo.",
  regiao: "❌ A Epic recusou por causa do país ou da moeda da conta.",
  limite: "⏸️ A Epic pediu para esperar antes de tentar de novo. Tente você mesmo mais tarde.",
  verificacao: "✋ Apareceu uma verificação anti-robô e eu parei. Abra a página de resgate e termine você.",
  login: "🔑 A conta da Epic saiu no navegador do servidor. Resgate pelo celular e entre de novo na conta lá.",
  naoAbriu: "⚠️ Não consegui usar a página de resgate. Resgate você pelo botão.",
  semResposta: "⚠️ Enviei o código, mas não entendi a resposta da Epic. Confira o saldo na conta; a página ficou aberta no servidor.",
};

async function novaMensagemDoCanal(m) {
  const { giftResgatar } = await ler(["giftResgatar"]);
  // O texto já fala em gift card: vai abrindo a página enquanto a foto é lida, para ganhar tempo
  const adiantar = giftResgatar && /gift\s*card|resgat|epicgames\.com\/redeem/i.test(m.texto) ? abrirEpic() : null;
  let lido;
  try { lido = await chamarGift({ acao: "ler", canal: m.canal, texto: m.texto, imagem: m.imagem }); }
  catch (e) {
    await guardar({ ultimoErro: "Gift card: " + String(e).slice(0, 150), ultimoErroQuando: Date.now() });
    lido = {};
  }
  if (lido.gift) await guardar({ ultimo: "gift card avisado (canal " + m.canal + ")", ultimoQuando: Date.now() });
  const daEpic = /fortnite|epic/i.test(lido.loja || m.texto);      // a loja lida na foto manda: não gasta tentativa com código de outra loja
  if (!(giftResgatar && lido.gift && lido.completo && daEpic)) {
    if (adiantar) await fecharEpic((await adiantar).tabId);
    return;
  }
  const r = await resgatarNaEpic(lido.codigo, adiantar);
  if (r.estado === "repetido") { if (adiantar) await fecharEpic((await adiantar).tabId); return; }
  const resposta = r.novo && r.estado !== "resgatado" ? "\nResposta da Epic: " + r.novo.replace(/\s+/g, " ").slice(0, 200) : "";
  await avisarGift("🎁 Resgate automático:\n" + (RESULTADOS_EPIC[r.estado] || RESULTADOS_EPIC.semResposta) + resposta, r.estado !== "resgatado" && r.estado !== "usado");
}

// Uma vez por dia confere se a conta da Epic continua logada, para não descobrir só na hora do gift card
async function conferirEpic() {
  const { giftLigado, giftResgatar, giftEpicConferida = 0 } = await ler(["giftLigado", "giftResgatar", "giftEpicConferida"]);
  if (!giftLigado || !giftResgatar || Date.now() - giftEpicConferida < UM_DIA_MS) return;
  await guardar({ giftEpicConferida: Date.now() });
  const epic = await abrirEpic();
  await fecharEpic(epic.tabId);
  if (epic.estado === "login") await avisarUmaVezPorDia("epic", "🔑 A conta da Epic saiu no navegador do servidor. Entre de novo em epicgames.com por lá para o resgate automático voltar a funcionar.");
}

chrome.alarms.onAlarm.addListener((a) => {
  if (a.name !== "olhar") return;
  vigiarNaVez().then(filaDoGift(conferirEpic));
});

// Uma mensagem de cada vez: duas ao mesmo tempo disputariam a mesma aba da Epic
let vezDoGift = Promise.resolve();
function filaDoGift(tarefa) {
  return () => { vezDoGift = vezDoGift.then(tarefa).catch((e) => guardar({ ultimoErro: "Gift card: " + String(e).slice(0, 150), ultimoErroQuando: Date.now() })); return vezDoGift; };
}
let vezDosVistos = Promise.resolve();

chrome.runtime.onMessage.addListener((msg, de, responder) => {
  if (!msg) return;
  if (msg.tipo === "giftVistos" && de.tab) {
    vezDosVistos = vezDosVistos.then(async () => {
      const { giftVistos = {}, giftCanal } = await ler(["giftVistos", "giftCanal"]);
      const canal = giftCanal || GIFT_CANAL_PADRAO;
      await guardar({ giftVistos: { [canal]: [...(giftVistos[canal] || []), ...msg.ids].slice(-400) } });
    }).then(() => responder({ ok: true }), () => responder({ ok: false }));
    return true;
  }
  if (msg.tipo === "giftMensagem" && de.tab) {
    filaDoGift(() => novaMensagemDoCanal(msg))().then(() => responder({ ok: true }));
    return true;                                     // resposta só no fim: mantém a extensão acordada até lá
  }
  if (msg.tipo === "giftSalvar") {
    guardar({ giftLigado: !!msg.ligado, giftResgatar: !!msg.resgatar, giftCanal: String(msg.canal || "").trim() || GIFT_CANAL_PADRAO })
      .then(vigiarNaVez).then(responder);
    return true;
  }
  if (msg.tipo === "testarGift") {                   // lê a última foto do canal e avisa no Telegram, sem resgatar
    (async () => {
      const v = await vigiarNaVez();
      if (!v.ok) return { erro: v.erro };
      await dormir(2500);
      const [r] = await chrome.scripting.executeScript({ target: { tabId: v.tabId }, func: () => window.__dcGift && window.__dcGift.ultimaFoto() });
      if (!r || !r.result) return { erro: "o canal abriu, mas não há foto nas últimas mensagens" };
      const { giftCanal } = await ler(["giftCanal"]);
      return chamarGift({ acao: "ler", teste: true, canal: giftCanal || GIFT_CANAL_PADRAO, texto: r.result.texto, imagem: r.result.imagem });
    })().catch((e) => ({ erro: String(e).slice(0, 160) })).then(async (r) => {
      await guardar({ giftEstado: "Teste do gift card: " + (r.erro ? r.erro
        : r.gift ? "li um código " + (r.completo ? "completo" : "incompleto") + (r.avisado ? " e avisei no Telegram." : ", mas o Telegram não aceitou o aviso.")
        : r.falhou ? "não consegui ler a foto (Gemini ocupado ou sem chave)." : "a última foto do canal não é um gift card. A leitura funcionou.") });
      responder(r);
    });
    return true;
  }
  if (msg.tipo === "testarEpic") {                   // só confere se está logada e se achou o campo; não envia nada
    filaDoGift(async () => {
      const epic = await abrirEpic();
      await fecharEpic(epic.tabId);
      await guardar({ giftEstado: "Teste da Epic: " + ({ pronto: "conta logada e campo do código encontrado.", login: "a conta não está logada neste navegador.",
        verificacao: "apareceu verificação anti-robô; o resgate automático pararia aqui." }[epic.estado] || "não achei o campo do código na página.") });
    })().then(() => responder({ ok: true }));
    return true;
  }
});
