// VIGIA DE GIFT CARDS — uso pessoal, separado das ofertas do Drop Certo. Vem DESLIGADO (liga na janelinha).
// Deixa um canal do WhatsApp aberto no WhatsApp Web e, quando sai mensagem nova, manda a foto e o texto para a
// função gift-aviso (Supabase), que lê o código e avisa no Telegram. Se o resgate automático estiver ligado,
// tenta o código UMA vez na página da loja (Epic ou Xbox); só repete se o site da loja cair no meio. Diante de verificação anti-robô ele para e avisa: não contorna.
// O resgate mexe na conta da pessoa e pode ir contra os termos da loja, por isso cada uma tem uma chave própria.

const GIFT_FUNCAO = SUPABASE + "/functions/v1/gift-aviso";
const GIFT_CANAL_PADRAO = "Suetam";
const GIFT_LOJAS = {
  epic: { nome: "Epic", url: "https://www.epicgames.com/redeem", chave: "giftResgatar", serve: /fortnite|epic/i,
          codigo: /^[A-Z0-9]{16}$/, pagina: naPaginaEpic, quadros: false },
  // No Xbox a janela do código pode ser um quadro (iframe) da loja da Microsoft: procura em todos os quadros
  xbox: { nome: "Xbox", url: "https://www.xbox.com/pt-BR/redeem", chave: "giftResgatarXbox", serve: /xbox|microsoft/i,
          codigo: /^[A-Z0-9]{25}$/, pagina: naPaginaXbox, quadros: true },
};
const lojaDoGift = (texto) => Object.values(GIFT_LOJAS).find((l) => l.serve.test(texto));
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
const avisarGift = (texto, loja) => chamarGift({ acao: "avisar", texto, botao: !!loja, loja: loja || "" });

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

  // Página de erro do próprio site (visto em 28/12/2026: "500 SERVER ERROR We are currently doing some updates to the site")
  if (!campo && /\b50[0-4]\s*(internal )?server error|doing some updates to the site|(bad gateway|service unavailable|gateway time-?out)/i.test(texto)) return { estado: "foraDoAr", texto, novo: texto.slice(0, 600) };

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


// ---- Roda DENTRO da página de resgate do Xbox (em cada quadro dela). Mesmo combinado da Epic. ----
function naPaginaXbox(acao, codigo, textoAntes) {
  const topo = window === window.top;
  if (!topo && (innerWidth < 250 || innerHeight < 200)) return { estado: "nada" };      // quadros invisíveis de login e medição
  const visivel = (el) => { const r = el.getBoundingClientRect(); return r.width > 2 && r.height > 2 && getComputedStyle(el).visibility !== "hidden"; };
  const rotulo = (e) => (e.innerText || e.value || e.getAttribute("aria-label") || "").trim().replace(/\s+/g, " ");
  const parado = (b) => b.disabled || b.getAttribute("aria-disabled") === "true";
  const texto = (document.body && document.body.innerText) || "";
  const botoes = [...document.querySelectorAll("button, [role='button'], input[type='submit'], a")].filter(visivel);
  if ([...document.querySelectorAll("iframe")].some((f) => { const r = f.getBoundingClientRect();
    return r.width > 60 && r.height > 60 && visivel(f) && /hcaptcha|arkoselabs|funcaptcha|recaptcha|challenges\.cloudflare/i.test(f.src || ""); })) return { estado: "verificacao" };
  if (/^login\./i.test(location.hostname) || [...document.querySelectorAll("input[type='password']")].some(visivel)
      || (topo && botoes.some((b) => /^(sign in|entrar|iniciar sess[ãa]o)$/i.test(rotulo(b))))) return { estado: "login" };

  const campo = [...document.querySelectorAll("input")].filter((i) => visivel(i) && /^(text|tel|)$/i.test(i.getAttribute("type") || "") && !i.closest("header, nav"))
    .find((i) => /c[óo]digo|code|25/i.test([i.name, i.id, i.placeholder, i.getAttribute("aria-label")].join(" ")));
  const avancar = botoes.find((b) => /^(avan[çc]ar|next|pr[óo]ximo|seguinte)$/i.test(rotulo(b)) && b.tagName !== "A");
  if (acao === "olhar") {
    if (campo && avancar) return { estado: "pronto", texto };
    // Abre a janela do código. Um clique antes de a página terminar de carregar se perde: sem janela em 4 s, clica de novo
    const janela = [...document.querySelectorAll("iframe, [role='dialog']")].some((j) => { const r = j.getBoundingClientRect(); return r.width > 250 && r.height > 200 && visivel(j); });
    const abrir = topo && !janela && Date.now() - (window.__dcAbriu || 0) > 4000 && botoes.find((b) => /^(resgatar agora|redeem now)\b/i.test(rotulo(b)));
    if (abrir) { window.__dcAbriu = Date.now(); abrir.click(); }
    return { estado: "carregando", texto };
  }
  if (acao === "escrever") {
    if (!campo) return { estado: "semCampo" };
    campo.focus();
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(campo, codigo.match(/.{5}/g).join("-"));
    campo.dispatchEvent(new Event("input", { bubbles: true }));
    campo.dispatchEvent(new Event("change", { bubbles: true }));
    return { estado: campo.value.replace(/[^A-Za-z0-9]/g, "").toUpperCase() === codigo ? "escrito" : "semCampo" };
  }
  if (acao === "enviar") {
    if (!campo || !avancar || parado(avancar)) return { estado: "botaoParado" };
    avancar.click();
    return { estado: "enviado" };
  }
  const antes = new Set(String(textoAntes || "").split("\n").map((l) => l.trim()));
  const novo = texto.split("\n").map((l) => l.trim()).filter((l) => l && !antes.has(l)).join("\n").slice(0, 600);
  if (/already (been )?(redeemed|used)|j[áa] (foi )?(resgatad|usad|utilizad)/i.test(novo)) return { estado: "usado", novo };
  if (/too many|muitas tentativas|try again later|tente novamente mais tarde/i.test(novo)) return { estado: "limite", novo };
  if (/region|country|regi[ãa]o|pa[íi]s/i.test(novo) && /not|n[ãa]o|can't|cannot/i.test(novo)) return { estado: "regiao", novo };
  if (/invalid|inv[áa]lid|incorret|incorrect|n[ãa]o (foi )?encontr|not found|check (the|your) code|verifique (o|seu) c[óo]digo|n[ãa]o funcion|didn't work|something went wrong|algo deu errado/i.test(novo)) return { estado: "invalido", novo };
  // Assinatura ou cobrança: a decisão é da pessoa, mesmo que o código seja bom
  if (/assinatura|subscri|renova|renew|forma de pagamento|payment method|cobran[çc]a|cobrad|charged/i.test(novo)) return { estado: "pagamento", novo };
  const confirmar = novo && botoes.find((b) => /^(confirmar|confirm)$/i.test(rotulo(b)) && !parado(b));
  if (confirmar) { confirmar.click(); return { estado: "confirmou", novo }; }
  if (/success|sucesso|foi adicionad|foram adicionad|has been added|was added|tudo pronto|all set|parab[ée]ns|congratulations/i.test(novo)) return { estado: "resgatado", novo };
  return { estado: "esperando", novo };
}
// ---------------------------------------------------------------------------------------------

// Com vários quadros, vale a resposta mais importante
const ORDEM_ESTADOS = ["verificacao", "login", "foraDoAr", "usado", "limite", "regiao", "invalido", "pagamento", "confirmou", "resgatado",
                       "pronto", "escrito", "enviado", "esperando", "botaoParado", "semCampo", "carregando", "nada"];
async function olharLoja(loja, tabId, acao, codigo, textoAntes) {
  try {
    if (/^https:\/\/login\./i.test((await chrome.tabs.get(tabId)).url || "")) return { estado: "login" };
    const respostas = (await chrome.scripting.executeScript({ target: { tabId, allFrames: loja.quadros }, func: loja.pagina, args: [acao, codigo || "", textoAntes || ""] }))
      .map((r) => r && r.result).filter(Boolean);
    if (!respostas.length) return { estado: "carregando" };
    const melhor = respostas.sort((a, b) => ORDEM_ESTADOS.indexOf(a.estado) - ORDEM_ESTADOS.indexOf(b.estado))[0];
    return Object.assign({}, melhor, { texto: respostas.map((r) => r.texto || "").join("\n") });
  } catch (_) { return { estado: "carregando" }; }     // a página está trocando de endereço
}

async function abrirLoja(loja) {
  const { giftAbaLoja } = await ler(["giftAbaLoja"]);
  if (giftAbaLoja) { try { await chrome.tabs.remove(giftAbaLoja); } catch (_) { /* já fechada */ } }   // sobra da vez anterior
  const aba = await chrome.tabs.create({ url: loja.url, active: false });
  await guardar({ giftAbaLoja: aba.id });
  const fim = Date.now() + 30000;
  let r = { estado: "carregando" }, seguidas = 0;
  while (Date.now() < fim) {
    await dormir(300);
    r = await olharLoja(loja, aba.id, "olhar");
    if (r.estado === "pronto" && ++seguidas >= 2) break;             // duas olhadas iguais: a página assentou
    if (["verificacao", "login", "foraDoAr"].includes(r.estado)) { if (++seguidas >= 4) break; }
    else if (r.estado === "carregando") seguidas = 0;
  }
  return { loja, tabId: aba.id, estado: r.estado, texto: r.texto || "", novo: r.novo };
}

const fecharLoja = async (tabId) => { try { await chrome.tabs.remove(tabId); } catch (_) { /* já fechada */ } await chrome.storage.local.remove("giftAbaLoja"); };

// Cada código é tentado uma vez. Só o site da loja fora do ar permite repetir, no máximo mais duas vezes.
const ESPERAS_FORA_DO_AR = [4000, 15000];
async function resgatarNaLoja(loja, codigo, abaPronta) {
  const { giftTentados = [] } = await ler(["giftTentados"]);
  if (giftTentados.includes(codigo)) return { estado: "repetido" };
  await guardar({ giftTentados: [...giftTentados, codigo].slice(-200) });
  const limite = Date.now() + 120000;                // o Chrome encerra tarefa longa da extensão: não começa outra depois disso
  let r = await tentarNaLoja(loja, codigo, abaPronta), caiuDepoisDeEnviar = false;
  for (const espera of ESPERAS_FORA_DO_AR) {
    if (r.estado !== "foraDoAr") break;
    caiuDepoisDeEnviar = caiuDepoisDeEnviar || !!r.enviado;
    if (Date.now() + espera > limite) break;
    await dormir(espera);
    r = await tentarNaLoja(loja, codigo);            // abrirLoja fecha a aba com erro
  }
  // O envio que caiu pode ter valido: "já usado" na repetição não prova que foi outra pessoa
  if (r.estado === "usado" && caiuDepoisDeEnviar) r.estado = "usadoAposQueda";
  return r;
}

// A aba só fica aberta quando a pessoa precisa terminar.
async function tentarNaLoja(loja, codigo, abaPronta) {
  const aba = await (abaPronta || abrirLoja(loja));
  const parou = (r) => ({ estado: ["verificacao", "login", "foraDoAr"].includes(r.estado) ? r.estado : "naoAbriu", novo: r.novo });
  if (aba.estado !== "pronto") return parou(aba);
  let r = await olharLoja(loja, aba.tabId, "escrever", codigo);
  if (r.estado !== "escrito") return parou(r);
  for (let i = 0; i < 40; i++) {                     // o botão pode levar um instante para acender (o Xbox confere o código antes)
    await dormir(200);
    r = await olharLoja(loja, aba.tabId, "enviar");
    if (r.estado !== "botaoParado") break;
  }
  const RECUSAS = ["usado", "invalido", "regiao", "limite"];
  if (r.estado === "botaoParado") {                  // não acendeu: a página pode já ter recusado o código
    r = await olharLoja(loja, aba.tabId, "resultado", "", aba.texto);
    if (!RECUSAS.includes(r.estado)) return { estado: "naoAbriu" };
    await fecharLoja(aba.tabId);
    return r;
  }
  if (r.estado !== "enviado") return parou(r);
  const fim = Date.now() + 40000;
  let confirmacoes = 0;
  while (Date.now() < fim) {
    await dormir(700);
    r = await olharLoja(loja, aba.tabId, "resultado", "", aba.texto);
    if (r.estado === "confirmou" && ++confirmacoes >= 4) break;
    if (!["confirmou", "esperando", "carregando", "nada"].includes(r.estado)) break;
  }
  if (r.estado === "resgatado" || RECUSAS.includes(r.estado)) await fecharLoja(aba.tabId);
  else if (r.estado === "foraDoAr") r.enviado = true;
  else if (!["verificacao", "login", "pagamento"].includes(r.estado)) r.estado = "semResposta";
  return r;
}

const RESULTADOS_GIFT = {
  resgatado: "✅ Resgatado na sua conta. Confira o saldo.",
  usado: "❌ O código já tinha sido usado por outra pessoa.",
  usadoAposQueda: "⚠️ O site da loja caiu depois que enviei o código. Tentei de novo e ela disse que ele já foi usado. Confira o saldo: pode ter entrado na sua conta na primeira vez.",
  foraDoAr: "⚠️ O site da loja está fora do ar. Tentei algumas vezes e não consegui confirmar. Tente você agora pelo botão, porque o código ainda pode estar valendo.",
  invalido: "❌ A loja não aceitou o código. Pode ser erro de leitura: confira na foto e tente você mesmo.",
  regiao: "❌ A loja recusou por causa do país ou da moeda da conta.",
  limite: "⏸️ A loja pediu para esperar antes de tentar de novo. Tente você mesmo mais tarde.",
  verificacao: "✋ Apareceu uma verificação anti-robô e eu parei. Abra a página de resgate e termine você.",
  login: "🔑 A conta saiu no navegador do servidor. Resgate pelo celular e entre de novo na conta lá.",
  pagamento: "✋ A loja falou em assinatura ou cobrança e eu parei antes de confirmar. A página ficou aberta no servidor para você decidir.",
  naoAbriu: "⚠️ Não consegui usar a página de resgate. Resgate você pelo botão.",
  semResposta: "⚠️ Enviei o código, mas não entendi a resposta da loja. Confira o saldo na conta; a página ficou aberta no servidor.",
};

async function novaMensagemDoCanal(m) {
  const ligadas = await ler(Object.values(GIFT_LOJAS).map((l) => l.chave));
  // O texto já fala em gift card de uma loja ligada: vai abrindo a página enquanto a foto é lida, para ganhar tempo
  const provavel = /gift\s*card|resgat|\/redeem/i.test(m.texto) ? lojaDoGift(m.texto) : null;
  const adiantar = provavel && ligadas[provavel.chave] ? abrirLoja(provavel) : null;
  const desistir = async () => { if (adiantar) await fecharLoja((await adiantar).tabId); };
  let lido;
  try { lido = await chamarGift({ acao: "ler", canal: m.canal, texto: m.texto, imagem: m.imagem }); }
  catch (e) {
    await guardar({ ultimoErro: "Gift card: " + String(e).slice(0, 150), ultimoErroQuando: Date.now() });
    lido = {};
  }
  if (lido.gift) await guardar({ ultimo: "gift card avisado (canal " + m.canal + ")", ultimoQuando: Date.now() });
  const loja = lojaDoGift(lido.loja || m.texto);      // a loja lida na foto manda: não gasta tentativa com código de outra loja
  if (!(lido.gift && loja && ligadas[loja.chave] && loja.codigo.test(lido.codigo || ""))) { await desistir(); return; }
  if (adiantar && loja !== provavel) await desistir();
  const r = await resgatarNaLoja(loja, lido.codigo, loja === provavel ? adiantar : null);
  if (r.estado === "repetido") { if (loja === provavel) await desistir(); return; }
  const resposta = r.novo && r.estado !== "resgatado" ? "\nResposta da loja: " + r.novo.replace(/\s+/g, " ").slice(0, 200) : "";
  await avisarGift("🎁 Resgate automático (" + loja.nome + "):\n" + (RESULTADOS_GIFT[r.estado] || RESULTADOS_GIFT.semResposta) + resposta,
                   r.estado !== "resgatado" && r.estado !== "usado" ? loja.nome : "");
}

// Uma vez por dia confere se as contas continuam logadas, para não descobrir só na hora do gift card
async function conferirContas() {
  const { giftLigado, giftContasConferidas = 0, ...ligadas } = await ler(["giftLigado", "giftContasConferidas", ...Object.values(GIFT_LOJAS).map((l) => l.chave)]);
  const lojas = Object.values(GIFT_LOJAS).filter((l) => ligadas[l.chave]);
  if (!giftLigado || !lojas.length || Date.now() - giftContasConferidas < UM_DIA_MS) return;
  await guardar({ giftContasConferidas: Date.now() });
  for (const loja of lojas) {
    const aba = await abrirLoja(loja);
    await fecharLoja(aba.tabId);
    if (aba.estado === "login") await avisarUmaVezPorDia(loja.nome, "🔑 A conta " + loja.nome + " saiu no navegador do servidor. Entre de novo por lá para o resgate automático voltar a funcionar.");
  }
}

chrome.alarms.onAlarm.addListener((a) => {
  if (a.name !== "olhar") return;
  vigiarNaVez().then(filaDoGift(conferirContas));
});

// Uma mensagem de cada vez: duas ao mesmo tempo disputariam a mesma aba da loja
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
    guardar({ giftLigado: !!msg.ligado, giftResgatar: !!msg.resgatar, giftResgatarXbox: !!msg.resgatarXbox, giftCanal: String(msg.canal || "").trim() || GIFT_CANAL_PADRAO })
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
  if (msg.tipo === "testarLoja" && GIFT_LOJAS[msg.loja]) {   // só confere se está logada e se achou o campo; não envia nada
    filaDoGift(async () => {
      const loja = GIFT_LOJAS[msg.loja];
      const aba = await abrirLoja(loja);
      let quadros = "";
      if (aba.estado === "carregando") {              // não achou: mostra de onde vêm os quadros, para corrigir com um print
        try {
          const [q] = await chrome.scripting.executeScript({ target: { tabId: aba.tabId }, func: () => [...document.querySelectorAll("iframe")]
            .filter((f) => f.getBoundingClientRect().width > 200).map((f) => { try { return new URL(f.src).hostname; } catch (_) { return "sem endereço"; } }).join(", ") });
          quadros = (q && q.result) || "nenhum";
        } catch (_) { quadros = "página não respondeu"; }
      }
      await fecharLoja(aba.tabId);
      await guardar({ giftEstado: "Teste do resgate " + loja.nome + ": " + ({ pronto: "conta logada e campo do código encontrado.", login: "a conta não está logada neste navegador.",
        verificacao: "apareceu verificação anti-robô; o resgate automático pararia aqui.", foraDoAr: "o site da loja está fora do ar agora; teste mais tarde." }[aba.estado] || "não achei o campo do código na página. Quadros: " + quadros + ".") });
    })().then(() => responder({ ok: true }));
    return true;
  }
});
