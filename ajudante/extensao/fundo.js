// Drop Certo - Ajudante (extensão). Roda no SEU navegador normal, já logado no Mercado Livre.
// De minuto em minuto olha se o robô pediu algum link; se pediu, abre o "Gerador de links" de
// afiliados numa aba, gera o meli.la e devolve ao robô. Não guarda nem vê a sua senha do ML.

const SUPABASE = "https://euctzxrnxeizgtnmlesn.supabase.co";
const CHAVE_PUBLICA = "sb_publishable_SMh-znhRJUnZCjBi4DH3hQ_yvkmIY6X";   // a mesma do site (pública)
const TABELA = SUPABASE + "/rest/v1/ajudante_pedidos";
const GERADOR = "https://www.mercadolivre.com.br/afiliados/linkbuilder";
const MAX_POR_HORA = 20;
const MAX_TENTATIVAS = 3;
const PAUSA_ENTRE_LINKS_MS = 20000;

let trabalhando = false;
importScripts("gift.js");                      // vigia de gift cards (uso pessoal, vem desligado)

chrome.runtime.onInstalled.addListener(() => chrome.alarms.create("olhar", { periodInMinutes: 1 }));
chrome.runtime.onStartup.addListener(() => chrome.alarms.create("olhar", { periodInMinutes: 1 }));
chrome.alarms.onAlarm.addListener((a) => { if (a.name === "olhar") rodada(); });
chrome.runtime.onMessage.addListener((msg, _de, responder) => {
  if (msg && msg.tipo === "testarBusca") {
    executarNaAba(msg.url, naPaginaBusca, [msg.loja]).then((r) => responder(r)).catch((e) => responder({ itens: [], erro: String(e) }));
    return true;
  }
  if (msg && msg.tipo === "testarCupons") {
    executarNaAba(msg.url, naPaginaCupons, []).then((r) => responder(r)).catch((e) => responder({ itens: [], erro: String(e) }));
    return true;
  }
  if (msg && msg.tipo === "testar") {
    gerarMeli(msg.url).then((r) => responder(r)).catch((e) => responder({ link: "", erro: String(e) }));
    return true;                                   // resposta assíncrona
  }
  if (msg && msg.tipo === "testarWhatsApp") {
    publicarWhatsApp(msg.canal || CANAL_WA_PADRAO, "Teste do Drop Certo\nlinha 2 do teste\nhttps://dropcerto.tech", IMAGEM_TESTE, false)
      .catch((e) => ({ erro: String(e) }))
      .then(async (r) => {
        if (r.ok) await guardar({ whatsappOk: true });   // libera o envio automático: o robô só pede depois deste teste passar
        await guardar({ estado: r.ok ? "Teste do WhatsApp: DEU CERTO — a foto e o texto ficaram prontos no canal (não enviei). Feche a prévia no X."
                                     : "Teste do WhatsApp: " + (r.erro || "sem resposta") + (r.etapa ? " [etapa: " + r.etapa + "]" : "") });
        try { responder(r); } catch (_) { /* janelinha já fechada */ }
      });
    return true;
  }
  if (msg && msg.tipo === "testarGemini") {
    prepararGemini({ skill: SKILL_PADRAO, prompt: "faca em video", imagem: IMAGEM_TESTE }, false)
      .catch((e) => ({ erro: String(e) }))
      .then(async (r) => {
        if (r.ok) await guardar({ geminiOk: true });  // libera os vídeos automáticos: o robô só pede depois deste teste passar
        // a janelinha fecha quando a aba do Gemini abre: o resultado fica guardado
        await guardar({ estado: r.ok ? "Teste do Gemini: DEU CERTO — habilidade, foto e texto entraram na caixa (não enviei; ela se limpa sozinha em 20 s). Pode fechar a aba do Gemini."
                                     : "Teste do Gemini: " + (r.erro || "sem resposta") + (r.etapa ? " [etapa: " + r.etapa + "]" : "") });
        try { responder(r); } catch (_) { /* janelinha já fechada */ }
      });
    return true;
  }
  if (msg && msg.tipo === "testarMuse") {
    prepararMuse({ prompt: "Teste do Drop Certo (não gere nada)", imagem: IMAGEM_TESTE }, false)
      .catch((e) => ({ erro: String(e) }))
      .then(async (r) => {
        if (r.ok) await guardar({ museOk: true });    // libera os vídeos do Muse: o robô só pede depois deste teste passar
        await guardar({ estado: r.ok ? "Teste do Muse: DEU CERTO — a foto e o texto entraram na caixa (não enviei; ela se limpa sozinha em 20 s). Pode fechar a aba do Muse."
                                     : "Teste do Muse: " + (r.erro || "sem resposta") + (r.etapa ? " [etapa: " + r.etapa + "]" : "") });
        try { responder(r); } catch (_) { /* janelinha já fechada */ }
      });
    return true;
  }
  if (msg && msg.tipo === "agora") { rodada().then(() => responder({ ok: true })); return true; }
});

const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

async function guardar(obj) { await chrome.storage.local.set(obj); }
async function ler(chaves) { return chrome.storage.local.get(chaves); }

async function cabecalhos(extra) {
  const { senha } = await ler(["senha"]);
  return Object.assign({ apikey: CHAVE_PUBLICA, Authorization: "Bearer " + CHAVE_PUBLICA,
                         "x-ajudante-chave": senha || "", "Content-Type": "application/json" }, extra || {});
}

async function sinalDeVida(precisaLogin) {
  const { geminiOk, whatsappOk, museOk } = await ler(["geminiOk", "whatsappOk", "museOk"]);     // só vira verdade depois que o teste do Gemini passa neste navegador
  const corpo = { loja: "_sistema", chave: "_batimento", status: "sinal",
                  dados: { precisa_login: !!precisaLogin, onde: "extensao", versao: chrome.runtime.getManifest().version, gemini: !!geminiOk, whatsapp: !!whatsappOk, muse: !!museOk },
                  feito_em: new Date().toISOString() };
  let r = await fetch(TABELA + "?chave=eq._batimento", {
    method: "PATCH", headers: await cabecalhos({ Prefer: "return=representation" }), body: JSON.stringify(corpo) });
  if (r.ok && (await r.json()).length) return true;
  r = await fetch(TABELA, { method: "POST", headers: await cabecalhos(), body: JSON.stringify(corpo) });
  return r.ok || r.status === 409;                 // false = senha do ajudante errada (ou tabela não criada)
}

async function responder(id, campos) {
  campos.feito_em = new Date().toISOString();
  await fetch(TABELA + "?id=eq." + id, { method: "PATCH", headers: await cabecalhos(), body: JSON.stringify(campos) });
}

function esperarCarregar(tabId, limiteMs) {
  return new Promise((resolver) => {
    const fim = setTimeout(() => { chrome.tabs.onUpdated.removeListener(ouvir); resolver(false); }, limiteMs);
    function ouvir(id, info) {
      if (id === tabId && info.status === "complete") {
        clearTimeout(fim); chrome.tabs.onUpdated.removeListener(ouvir); resolver(true);
      }
    }
    chrome.tabs.onUpdated.addListener(ouvir);
  });
}

// ---- Estas duas funções rodam DENTRO da página do Mercado Livre ----------------------------
async function naPaginaGerador(urlProduto) {
  const esperar = (ms) => new Promise((r) => setTimeout(r, ms));
  const acharMeli = () => {
    const textos = [document.body ? document.body.innerText : ""];
    document.querySelectorAll("input, textarea").forEach((e) => textos.push(e.value || ""));
    for (const t of textos) { const m = t.match(/https?:\/\/meli\.la\/[A-Za-z0-9]+/); if (m) return m[0]; }
    return "";
  };
  let caixa = null;
  for (let i = 0; i < 30 && !caixa; i++) { caixa = document.querySelector("textarea"); if (!caixa) await esperar(500); }
  if (!caixa) return { link: "", erro: "não achei a caixa de URLs no gerador de links" };
  const definir = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set;
  caixa.focus();
  definir.call(caixa, urlProduto);                  // o site é feito em React: precisa avisar a mudança
  caixa.dispatchEvent(new Event("input", { bubbles: true }));
  caixa.dispatchEvent(new Event("change", { bubbles: true }));
  let botao = null;
  for (let i = 0; i < 20; i++) {
    botao = [...document.querySelectorAll("button")].find((b) => /^\s*gerar\s*$/i.test(b.innerText || ""));
    if (botao && !botao.disabled) break;
    await esperar(500);
  }
  if (!botao) return { link: "", erro: "não achei o botão Gerar" };
  if (botao.disabled) return { link: "", erro: "o botão Gerar ficou apagado (o endereço do produto não foi aceito)" };
  botao.click();
  for (let i = 0; i < 40; i++) { const l = acharMeli(); if (l) return { link: l }; await esperar(500); }
  const aviso = (document.body.innerText.match(/(n[ãa]o (foi )?poss[ií]vel[^\n]{0,120}|erro[^\n]{0,120}|inv[áa]lid[^\n]{0,120})/i) || [""])[0];
  return { link: "", erro: "o gerador não devolveu o link" + (aviso ? " (" + aviso + ")" : "") };
}

async function naPaginaProduto() {
  const esperar = (ms) => new Promise((r) => setTimeout(r, ms));
  const acharMeli = () => {
    for (const e of document.querySelectorAll("input, textarea")) {
      const m = (e.value || "").match(/https?:\/\/meli\.la\/[A-Za-z0-9]+/); if (m) return m[0];
    }
    return "";
  };
  let botao = null;
  for (let i = 0; i < 20 && !botao; i++) {
    botao = [...document.querySelectorAll("button, a")].find((b) => /^\s*compartilhar\s*$/i.test(b.innerText || "")
              && b.getBoundingClientRect().top < 140);              // o da barra preta de Afiliados, no topo
    if (!botao) await esperar(500);
  }
  if (!botao) return { link: "", erro: "não achei o botão Compartilhar da barra de Afiliados" };
  botao.click();
  for (let i = 0; i < 30; i++) { const l = acharMeli(); if (l) return { link: l }; await esperar(500); }
  return { link: "", erro: "a janela Gerar link não mostrou o meli.la" };
}

// Lê a lista de produtos de uma página de busca (Terabyte ou Amazon) do jeito que ela aparece para você.
async function naPaginaBusca(loja) {
  const esperar = (ms) => new Promise((r) => setTimeout(r, ms));
  const num = (t) => { const m = String(t || "").match(/([\d.]+,\d{2})/); return m ? parseFloat(m[1].replace(/\./g, "").replace(",", ".")) : null; };
  await esperar(2500);
  window.scrollTo(0, 1500); await esperar(800); window.scrollTo(0, 0);     // carrega as fotos de baixo
  const itens = [];
  if (loja === "busca_amazon") {
    document.querySelectorAll('div[data-component-type="s-search-result"][data-asin]').forEach((c) => {
      const asin = c.getAttribute("data-asin");
      if (!asin || /patrocinado/i.test(c.innerText || "")) return;
      const nome = ((c.querySelector("h2") || {}).innerText || "").trim();
      const preco = num((c.querySelector(".a-price:not(.a-text-price) .a-offscreen") || {}).textContent);
      const antigo = num((c.querySelector(".a-price.a-text-price .a-offscreen") || {}).textContent);
      const img = c.querySelector("img.s-image");
      if (nome && preco) itens.push({ id: asin, nome, preco, preco_antigo: antigo, link: "https://www.amazon.com.br/dp/" + asin,
                                      imagem: img ? img.src : "" });
    });
  } else {
    const vistos = new Set();
    document.querySelectorAll('a[href*="/produto/"]').forEach((a) => {
      const href = a.href.split("?")[0].split("#")[0];
      if (vistos.has(href)) return;
      let cartao = a;
      for (let i = 0; i < 7; i++) {
        if (/R\$\s*\d/.test(cartao.innerText || "") && cartao.querySelector("img")) break;
        cartao = cartao.parentElement;
        if (!cartao) return;
      }
      const texto = cartao.innerText || "";
      if (!/R\$\s*\d/.test(texto)) return;
      if (new Set([...cartao.querySelectorAll('a[href*="/produto/"]')].map((x) => x.href.split("?")[0])).size > 1) return;
      if (/esgotad|indispon[ií]vel|avise-me|todos vendidos/i.test(texto)) return;
      const semParcelas = texto.replace(/\d+\s*x\s*(de\s*)?R\$\s*[\d.]+,\d{2}/gi, " ");
      const valores = [...semParcelas.matchAll(/R\$\s*([\d.]+,\d{2})/g)].map((m) => num(m[1])).filter(Boolean);
      if (!valores.length) return;
      const preco = Math.min(...valores), maior = Math.max(...valores);
      const img = cartao.querySelector("img");
      const nome = (a.getAttribute("title") || (img && img.getAttribute("alt")) || a.innerText || "").trim();
      if (!nome) return;
      vistos.add(href);
      itens.push({ id: href, nome, preco, preco_antigo: maior > preco ? maior : null, link: href,
                   imagem: img ? (img.getAttribute("data-src") || img.currentSrc || img.src || "") : "" });
    });
  }
  if (itens.length) return { itens: itens.slice(0, 24) };
  const exemplo = document.querySelector('a[href*="/produto/"], div[data-component-type="s-search-result"]');
  return { itens: [], erro: "não achei produtos na página (" + location.href.slice(0, 80) + ")",
           amostra: (exemplo ? (exemplo.closest("div") || exemplo).outerHTML : (document.body.innerText || "")).slice(0, 500) };
}

// Lê a página de cupons da loja (Terabyte ou Mercado Livre) do jeito que ela aparece para você.
// Não clica em nada (não ativa nem resgata cupom): só copia o que está escrito.
async function naPaginaCupons() {
  const esperar = (ms) => new Promise((r) => setTimeout(r, ms));
  await esperar(3000);
  for (const y of [1200, 2600, 4000, 0]) { window.scrollTo(0, y); await esperar(600); }
  const temValor = (t) => /\d{1,2}\s?%|R\$\s?\d/.test(t);
  const temSinal = (t) => /\boff\b|cupom|cupon|desconto/i.test(t);
  const serve = (e) => {
    const t = (e.innerText || "").trim();
    return t.length >= 12 && t.length <= 420 && t.split("\n").filter((l) => l.trim()).length >= 2 && temValor(t) && temSinal(t);
  };
  const itens = [];
  document.querySelectorAll("li, article, section, div").forEach((e) => {
    if (e.closest("header, footer, nav") || !serve(e)) return;
    if ([...e.querySelectorAll("li, article, section, div")].some(serve)) return;     // fica só com o menor "cartão"
    const t = e.innerText.trim();
    const cod = e.querySelector("input[value], [data-coupon], [data-code], [data-clipboard-text]");
    const codigo = cod ? (cod.value || cod.getAttribute("data-coupon") || cod.getAttribute("data-code") || cod.getAttribute("data-clipboard-text") || "") : "";
    const linha = codigo && !t.includes(codigo) ? t + "\nCódigo: " + codigo : t;
    if (!itens.includes(linha)) itens.push(linha);
  });
  const texto = (document.body ? document.body.innerText : "").slice(0, 7000);
  if (!itens.length && !temValor(texto)) return { itens: [], texto: "", erro: "não achei cupons na página (" + location.href.slice(0, 80) + ")", amostra: texto.slice(0, 400) };
  return { itens: itens.slice(0, 30), texto };
}
// ---------------------------------------------------------------------------------------------

// Abas que o ajudante abre e que podem ficar esquecidas (o Chrome às vezes encerra o ajudante no meio do trabalho,
// antes de ele fechar a aba). Elas se acumulavam às dezenas e estouravam a memória do servidor.
const PADRAO_ABAS_DO_AJUDANTE = /terabyteshop\.com\.br|amazon\.com\.br\/s\?|mercadolivre\.com\.br\/(afiliados|cupons|ofertas)|mercadolivre\.com\.br\/l\//i;

async function lembrarAba(id) {
  const { abasAjudante = {} } = await ler(["abasAjudante"]);
  abasAjudante[id] = Date.now();
  await guardar({ abasAjudante });
}
async function esquecerAba(id) {
  const { abasAjudante = {} } = await ler(["abasAjudante"]);
  delete abasAjudante[id];
  await guardar({ abasAjudante });
}
async function limparAbasEsquecidas() {
  const { abasAjudante = {} } = await ler(["abasAjudante"]);
  const agora = Date.now();
  for (const [id, quando] of Object.entries(abasAjudante)) {          // as que o ajudante abriu há mais de 3 minutos
    if (agora - quando > 180000) { try { await chrome.tabs.remove(Number(id)); } catch (_) { /* já fechada */ } delete abasAjudante[id]; }
  }
  await guardar({ abasAjudante });
  const todas = await chrome.tabs.query({});                          // sobras de antes desta versão: lojas em segundo plano
  const sobras = todas.filter((t) => !t.active && !t.pinned && PADRAO_ABAS_DO_AJUDANTE.test(t.url || t.pendingUrl || ""));
  for (const t of sobras.slice(0, 200)) { try { await chrome.tabs.remove(t.id); } catch (_) { /* já fechada */ } }
}

async function executarNaAba(endereco, funcao, args) {
  const aba = await chrome.tabs.create({ url: endereco, active: false });
  await lembrarAba(aba.id);
  try {
    await esperarCarregar(aba.id, 45000);
    const atual = await chrome.tabs.get(aba.id);
    if (/\/login|\/jms\/|registration|account-verification/i.test(atual.url || "")) {
      return { link: "", login: true, erro: "o Mercado Livre pediu login" };
    }
    await dormir(1500);
    const [res] = await chrome.scripting.executeScript({ target: { tabId: aba.id }, func: funcao, args: args || [] });
    return (res && res.result) || { link: "", erro: "a página não respondeu" };
  } catch (e) {
    return { link: "", erro: String(e).slice(0, 160) };
  } finally {
    try { await chrome.tabs.remove(aba.id); } catch (_) { /* aba já fechada */ }
    try { await esquecerAba(aba.id); } catch (_) { /* segue */ }
  }
}

async function gerarMeli(urlProduto) {
  let r = await executarNaAba(GERADOR, naPaginaGerador, [urlProduto]);
  if (r.link || r.login) return r;
  const erroGerador = r.erro;
  r = await executarNaAba(urlProduto, naPaginaProduto, []);       // plano B: botão Compartilhar do produto
  if (!r.link && !r.login) r.erro = "gerador: " + erroGerador + " | produto: " + r.erro;
  return r;
}

async function rodada() {
  if (trabalhando) return;
  trabalhando = true;
  try {
    const { senha } = await ler(["senha"]);
    if (!senha) { await guardar({ estado: "Falta colar a senha do ajudante (clique no ícone da extensão)." }); return; }
    if (!(await sinalDeVida(false))) {
      await guardar({ estado: "A senha do ajudante não foi aceita. Confira se copiou certo." });
      chrome.action.setBadgeText({ text: "!" });
      return;
    }
    try { await limparAbasEsquecidas(); } catch (_) { /* segue */ }
    try { await videoGemini(); } catch (e) { await guardar({ ultimoErro: "Gemini: " + String(e).slice(0, 150), ultimoErroQuando: Date.now() }); }
    const r = await fetch(TABELA + "?status=eq.pendente&loja=in.(ml,busca_terabyte,busca_amazon,cupons_terabyte,cupons_ml,whatsapp)&select=id,loja,chave,url,dados&order=criado_em.asc&limit=3",
                          { headers: await cabecalhos() });
    const pedidos = r.ok ? await r.json() : [];
    let { feitos = [], total = 0 } = await ler(["feitos", "total"]);
    for (const p of pedidos) {
      feitos = feitos.filter((t) => Date.now() - t < 3600000);
      if (feitos.length >= MAX_POR_HORA) break;
      if (p.loja === "whatsapp") {                             // publicar no canal do WhatsApp
        const d = p.dados || {};
        let w;
        try { w = await publicarWhatsApp(d.canal || CANAL_WA_PADRAO, String(d.texto || ""), p.url || "", true); }
        catch (e) { w = { erro: String(e).slice(0, 160) }; }
        if (w.ok) {
          await responder(p.id, { status: "pronto" });
          total += 1;
          await guardar({ ultimo: "WhatsApp: " + String(d.texto || "").split("\n")[0].slice(0, 40), ultimoQuando: Date.now(), total });
        } else {
          await responder(p.id, { status: "erro", erro: "WhatsApp (" + (w.etapa || "início") + "): " + (w.erro || "sem detalhe") });
          await guardar({ ultimoErro: "WhatsApp: " + (w.erro || ""), ultimoErroQuando: Date.now() });
        }
        await dormir(8000);
        continue;
      }
      if (String(p.loja).startsWith("cupons_")) {             // página de cupons da loja
        const c = await executarNaAba(p.url, naPaginaCupons, []);
        feitos.push(Date.now());
        const dados = p.dados || {};
        if (c.login) {
          await responder(p.id, { status: "erro", erro: "a loja pediu login: entre na sua conta neste navegador" });
        } else if ((c.itens && c.itens.length) || c.texto) {
          dados.itens = c.itens || []; dados.texto = c.texto || "";
          await responder(p.id, { status: "pronto", dados });
          total += 1;
          await guardar({ ultimo: "cupons: " + p.loja.replace("cupons_", "") + " (" + dados.itens.length + ")", ultimoQuando: Date.now(), total });
        } else {
          await responder(p.id, { status: "erro", erro: (c.erro || "sem resultado") + (c.amostra ? " | amostra: " + c.amostra : "") });
          await guardar({ ultimoErro: c.erro || "", ultimoErroQuando: Date.now() });
        }
        await guardar({ feitos });
        await dormir(PAUSA_ENTRE_LINKS_MS);
        continue;
      }
      if (String(p.loja).startsWith("busca_")) {              // busca na Terabyte / Amazon
        const b = await executarNaAba(p.url, naPaginaBusca, [p.loja]);
        feitos.push(Date.now());
        const dados = p.dados || {};
        if (b.itens && b.itens.length) {
          dados.resultado = b.itens;
          await responder(p.id, { status: "pronto", dados });
          total += 1;
          await guardar({ ultimo: "busca: " + (dados.termo || "") + " (" + b.itens.length + " produtos)", ultimoQuando: Date.now(), total });
        } else {
          await responder(p.id, { status: "erro", erro: (b.erro || "sem resultado") + (b.amostra ? " | amostra: " + b.amostra : "") });
          await guardar({ ultimoErro: b.erro || "", ultimoErroQuando: Date.now() });
        }
        await guardar({ feitos });
        await dormir(PAUSA_ENTRE_LINKS_MS);
        continue;
      }
      const res = await gerarMeli(p.url);
      feitos.push(Date.now());
      if (res.login) {
        await sinalDeVida(true);
        chrome.action.setBadgeText({ text: "!" });
        await guardar({ estado: "O Mercado Livre pediu login. Entre na sua conta neste navegador.", feitos });
        return;
      }
      if (res.link) {
        await responder(p.id, { status: "pronto", link: res.link });
        total += 1;
        await guardar({ ultimo: res.link, ultimoQuando: Date.now(), total });
      } else {
        const dados = p.dados || {};
        dados.tentativas = (dados.tentativas || 0) + 1;
        if (dados.tentativas >= MAX_TENTATIVAS) await responder(p.id, { status: "erro", dados, erro: res.erro || "sem detalhe" });
        else await responder(p.id, { dados });
        await guardar({ ultimoErro: res.erro || "", ultimoErroQuando: Date.now() });
      }
      await guardar({ feitos });
      await dormir(PAUSA_ENTRE_LINKS_MS);
    }
    chrome.action.setBadgeText({ text: "" });
    await guardar({ estado: "Ligado. Última olhada: " + new Date().toLocaleTimeString("pt-BR"), feitos });
  } catch (e) {
    await guardar({ estado: "Sem conexão com o robô agora (" + String(e).slice(0, 80) + ")." });
  } finally {
    trabalhando = false;
  }
}


// =============================================================================================
// VÍDEO PELO GEMINI — abre o Gemini (já logado na conta do projeto), chama a habilidade com "@",
// cola a foto do produto, envia, espera o vídeo e devolve ao robô em pedaços (tabela de pedidos).
// Um vídeo por vez. Como demora minutos, o trabalho continua de uma "olhada" para a outra (estado "gv").
// =============================================================================================
const GEMINI = "https://gemini.google.com/app?hl=pt-BR";
const SKILL_PADRAO = "criador-videos-drop-certo-v6";
const IMAGEM_TESTE = "https://raw.githubusercontent.com/pedrosantanapsn-create/drop-certo-robo/main/robo/recursos/mascote.jpg";
const GEMINI_LIMITE_MS = 12 * 60 * 1000;
const PEDACO = 600000;

async function imagemComoDataUrl(endereco) {
  const r = await fetch(endereco);
  if (!r.ok) throw new Error("não consegui baixar a foto do produto (" + r.status + ")");
  const blob = await r.blob();
  const bytes = new Uint8Array(await blob.arrayBuffer());
  let bin = "";
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
  return "data:" + (blob.type || "image/jpeg") + ";base64," + btoa(bin);
}

// ---- Roda DENTRO da página do Gemini: escolhe a habilidade, cola a foto, escreve e (se enviar) manda ----
async function naPaginaGemini(skill, prompt, dataUrl, enviar) {
  const esperar = (ms) => new Promise((r) => setTimeout(r, ms));
  const visivel = (el) => { const r = el.getBoundingClientRect(); return r.width > 2 && r.height > 2; };
  const ate = async (fn, limite) => { const fim = Date.now() + limite; while (Date.now() < fim) { const v = fn(); if (v) return v; await esperar(300); } return null; };
  const clicar = (el) => { for (const t of ["pointerdown", "mousedown", "pointerup", "mouseup", "click"]) el.dispatchEvent(new MouseEvent(t, { bubbles: true, cancelable: true, view: window })); };
  const noFim = (el) => { el.focus(); const s = getSelection(); s.selectAllChildren(el); s.collapseToEnd(); };

  const editor = await ate(() => [...document.querySelectorAll('rich-textarea [contenteditable="true"], div.ql-editor[contenteditable="true"], [contenteditable="true"][role="textbox"]')].find(visivel), 25000);
  if (!editor) return { erro: "não achei a caixa de texto do Gemini", etapa: "caixa" };
  const area = editor.closest("input-area-v2, .input-area, .text-input-field, form") || editor.parentElement.parentElement.parentElement.parentElement;

  // 0) rascunho antigo (o Gemini guarda o que ficou na caixa sem enviar): limpa antes de começar
  const limpar = async () => {
    for (const b of [...area.querySelectorAll("button")].filter(visivel)
      .filter((x) => /remover|remove|excluir|cancelar envio/i.test((x.getAttribute("aria-label") || "") + " " + (x.getAttribute("mattooltip") || "")))) { clicar(b); await esperar(300); }
    if ((editor.innerText || "").trim()) { editor.focus(); getSelection().selectAllChildren(editor); document.execCommand("delete", false); await esperar(300); }
  };
  await limpar();

  // 1) habilidade: "@" abre a lista
  noFim(editor);
  document.execCommand("insertText", false, "@");
  // A opção fica numa lista logo abaixo (ou acima) da caixa: "nome-da-habilidade  descrição comprida…".
  // Pega o menor elemento visível perto da caixa cujo texto traz o nome (a barra lateral fica de fora).
  const acharOpcao = () => {
    const c = area.getBoundingClientRect(), nome = skill.toLowerCase();
    return [...document.querySelectorAll("body *")]
      .filter((e) => !editor.contains(e) && !e.contains(editor) && visivel(e))
      .filter((e) => { const r = e.getBoundingClientRect();
                       return r.left >= c.left - 60 && r.right <= c.right + 60 && r.top > c.top - 420 && r.bottom < c.bottom + 420; })
      .filter((e) => (e.innerText || "").toLowerCase().includes(nome))
      .sort((x, y) => (x.innerText || "").length - (y.innerText || "").length)[0];
  };
  const entrou = () => (editor.innerText || "").toLowerCase().includes(skill.toLowerCase());
  let opcao = await ate(acharOpcao, 3500);
  if (!opcao) {                                   // lista comprida: filtra digitando o começo do nome
    document.execCommand("insertText", false, skill.slice(0, 10));
    opcao = await ate(acharOpcao, 6000);
  }
  if (!opcao) return { erro: "a habilidade @" + skill + " não apareceu na lista do Gemini", etapa: "habilidade" };
  // clica no item e, se não entrar, nos elementos em volta dele (o clique pode estar ligado à linha inteira)
  let alvo = opcao;
  for (let i = 0; i < 4 && alvo && !entrou(); i++) {
    clicar(alvo);
    await esperar(900);
    alvo = alvo.parentElement;
  }
  if (!entrou()) {                                // último recurso: Enter/Tab na caixa, como no teclado
    for (const tecla of ["Enter", "Tab"]) {
      if (entrou()) break;
      editor.focus();
      for (const t of ["keydown", "keyup"]) editor.dispatchEvent(new KeyboardEvent(t, { key: tecla, code: tecla, keyCode: tecla === "Enter" ? 13 : 9, which: tecla === "Enter" ? 13 : 9, bubbles: true, cancelable: true }));
      await esperar(900);
    }
  }
  if (!entrou()) return { erro: "achei a habilidade na lista, mas o clique não a colocou na caixa de texto", etapa: "habilidade" };

  // 2) foto do produto: colar (como o Ctrl+V); se não pegar, pelo campo de arquivo ou arrastando
  const blob = await (await fetch(dataUrl)).blob();
  const arquivo = new File([blob], "produto.jpg", { type: blob.type || "image/jpeg" });
  const transf = () => { const d = new DataTransfer(); d.items.add(arquivo); return d; };
  const temFoto = () => [...area.querySelectorAll("img")].some((i) => visivel(i) && /^(blob:|data:|https:\/\/lh3\.)/.test(i.src || "") && i.getBoundingClientRect().width > 24)
    || !!area.querySelector('uploader-file-preview, .file-preview, [data-test-id*="preview"], .attachment-preview-wrapper');
  noFim(editor);
  editor.dispatchEvent(new ClipboardEvent("paste", { clipboardData: transf(), bubbles: true, cancelable: true }));
  let foto = await ate(temFoto, 7000);
  if (!foto) {
    const campo = document.querySelector('input[type="file"]');
    if (campo) { campo.files = transf().files; campo.dispatchEvent(new Event("change", { bubbles: true })); foto = await ate(temFoto, 7000); }
  }
  if (!foto) {
    for (const t of ["dragenter", "dragover", "drop"]) editor.dispatchEvent(new DragEvent(t, { dataTransfer: transf(), bubbles: true, cancelable: true }));
    foto = await ate(temFoto, 7000);
  }
  if (!foto) return { erro: "não consegui anexar a foto do produto no Gemini", etapa: "foto" };
  await esperar(3500);                              // tempo de a foto subir

  // 3) texto
  noFim(editor);
  document.execCommand("insertText", false, " " + prompt);
  await esperar(600);
  if (!enviar) {                                    // teste: mostra por 20 s e limpa, para não ficar rascunho salvo
    setTimeout(() => { limpar(); }, 20000);
    return { ok: true, preparado: true };
  }

  // 4) enviar
  const botao = () => [...document.querySelectorAll("button")].filter(visivel)
    .find((b) => /enviar mensagem|send message|^enviar$|^send$/i.test((b.getAttribute("aria-label") || "").trim()) && !b.disabled && b.getAttribute("aria-disabled") !== "true")
    || [...area.querySelectorAll("button.send-button, button[class*='send']")].filter(visivel).find((b) => !b.disabled);
  const b = await ate(botao, 15000);
  if (!b) return { erro: "o botão de enviar do Gemini não ficou disponível", etapa: "enviar" };
  clicar(b);
  const foi = await ate(() => (editor.innerText || "").trim().length < 3 || /\/app\/[0-9a-f]{8,}/.test(location.pathname), 15000);
  if (!foi) return { erro: "cliquei em enviar mas a mensagem não saiu", etapa: "enviar" };
  return { ok: true };
}

// ---- Roda DENTRO da página do Gemini: o vídeo já ficou pronto? Se sim, devolve o arquivo ----
async function naPaginaGeminiVideo() {
  const videos = [...document.querySelectorAll("video")];
  const v = videos[videos.length - 1];
  const endereco = v ? (v.currentSrc || v.src || (v.querySelector("source") || {}).src || "") : "";
  const respostas = [...document.querySelectorAll("model-response, .model-response-text, message-content")];
  let ultimo = respostas.length ? (respostas[respostas.length - 1].innerText || "").trim().slice(0, 400) : "";
  if (!ultimo) {                                  // nomes internos mudaram: pega o fim do texto da conversa (a última resposta)
    const area = document.querySelector("main") || document.body;
    ultimo = (area.innerText || "").replace(/\s+/g, " ").trim().slice(-400);
  }
  if (!endereco) return { aguardando: true, texto: ultimo };
  try {
    const r = await fetch(endereco, { credentials: "include" });
    if (!r.ok) return { endereco, erro: "o Gemini recusou o download (" + r.status + ")" };
    const blob = await r.blob();
    const b64 = await new Promise((ok, falha) => { const l = new FileReader(); l.onload = () => ok(String(l.result).split(",")[1] || ""); l.onerror = () => falha(l.error); l.readAsDataURL(blob); });
    return { endereco, b64, tipo: blob.type || "video/mp4" };
  } catch (e) {
    return { endereco, erro: String(e).slice(0, 120) };   // o fundo tenta baixar direto
  }
}
// ---------------------------------------------------------------------------------------------

async function prepararGemini(d, enviar) {
  const dataUrl = await imagemComoDataUrl(d.imagem);
  const aba = await chrome.tabs.create({ url: GEMINI, active: true });
  await esperarCarregar(aba.id, 45000);
  await dormir(4000);
  const atual = await chrome.tabs.get(aba.id);
  if (!/^https:\/\/gemini\.google\.com\//.test(atual.url || "")) {
    try { await chrome.tabs.remove(aba.id); } catch (_) { /* já fechada */ }
    return { erro: "o Gemini pediu login: entre na conta do projeto neste navegador", login: true };
  }
  let res;
  try {
    const [r] = await chrome.scripting.executeScript({ target: { tabId: aba.id }, func: naPaginaGemini,
                                                       args: [d.skill || SKILL_PADRAO, d.prompt || "faca em video", dataUrl, !!enviar] });
    res = (r && r.result) || { erro: "a página do Gemini não respondeu" };
  } catch (e) { res = { erro: String(e).slice(0, 160) }; }
  if (res.erro) { try { await chrome.tabs.remove(aba.id); } catch (_) { /* já fechada */ } }
  res.tabId = aba.id;
  return res;                                       // no teste (enviar=false) a aba fica aberta para você conferir
}

async function videoGemini() {
  let { gv } = await ler(["gv"]);
  if (!gv) {
    const r = await fetch(TABELA + "?status=eq.pendente&loja=eq.video_gemini&select=id,url,dados&order=criado_em.asc&limit=1",
                          { headers: await cabecalhos() });
    const lista = r.ok ? await r.json() : [];
    if (!lista.length) return;
    const p = lista[0], dados = p.dados || {};
    await guardar({ estado: "Gemini: preparando o vídeo de " + String(dados.nome || "").slice(0, 40) + "…" });
    let res;
    const ehMuse = dados.gerador === "muse";
    if (ehMuse) await guardar({ estado: "Muse: preparando o vídeo de " + String(dados.nome || "").slice(0, 40) + "…" });
    try { res = ehMuse ? await prepararMuse({ prompt: dados.prompt, imagem: p.url, conversa: dados.conversa }, true)
                       : await prepararGemini({ skill: dados.skill, prompt: dados.prompt, imagem: p.url }, true); }
    catch (e) { res = { erro: String(e).slice(0, 160) }; }
    if (!res.ok) {
      const quem = ehMuse ? "Muse" : "Gemini";
      await responder(p.id, { status: "erro", erro: quem + " (" + (res.etapa || "início") + "): " + (res.erro || "sem detalhe") });
      await guardar({ ultimoErro: quem + ": " + (res.erro || ""), ultimoErroQuando: Date.now() });
      return;
    }
    await guardar({ gv: { id: p.id, tabId: res.tabId, inicio: Date.now(), dados, antes: res.antes || [] } });
    return;
  }
  // Já tem um vídeo sendo gerado: ficou pronto?
  const fechar = async () => { try { await chrome.tabs.remove(gv.tabId); } catch (_) { /* já fechada */ } await chrome.storage.local.remove("gv"); };
  if (gv.dados && gv.dados.gerador === "muse") { await acompanharMuse(gv, fechar); return; }
  let res;
  try {
    const [r] = await chrome.scripting.executeScript({ target: { tabId: gv.tabId }, func: naPaginaGeminiVideo });
    res = (r && r.result) || { aguardando: true };
  } catch (e) {
    await responder(gv.id, { status: "erro", erro: "Gemini: a aba do vídeo foi fechada (" + String(e).slice(0, 80) + ")" });
    await fechar();
    return;
  }
  const minutos = Math.round((Date.now() - gv.inicio) / 60000);
  if (res.aguardando) {
    const recusa = /n[ãa]o (posso|consigo|foi poss[íi]vel|[ée] poss[íi]vel)|limite|atingiu|cota|amanh[ãa]|tente novamente|try again|can't|cannot|upgrade/i.test(res.texto || "")
                   && !/gerar o seu v[íi]deo|generating/i.test(res.texto || "");
    if ((recusa && minutos >= 2) || Date.now() - gv.inicio > GEMINI_LIMITE_MS) {
      await responder(gv.id, { status: "erro", erro: "Gemini não entregou o vídeo em " + minutos + " min. Resposta: " + (res.texto || "(vazia)").slice(0, 300) });
      await fechar();
    } else {
      await guardar({ estado: "Gemini: gerando o vídeo (" + minutos + " min)…" });
    }
    return;
  }
  let b64 = res.b64 || "";
  if (!b64 && res.endereco && /^https:/.test(res.endereco)) {      // plano B: o fundo baixa direto (com o login do navegador)
    try {
      const r = await fetch(res.endereco, { credentials: "include" });
      if (r.ok) {
        const bytes = new Uint8Array(await r.arrayBuffer());
        let bin = "";
        for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
        b64 = btoa(bin);
      }
    } catch (_) { /* fica sem */ }
  }
  if (!b64 || b64.length < 20000) {
    if (Date.now() - gv.inicio > GEMINI_LIMITE_MS) {
      await responder(gv.id, { status: "erro", erro: "Gemini: o vídeo apareceu mas não consegui baixar (" + (res.erro || "arquivo vazio") + ")" });
      await fechar();
    }
    return;                                        // tenta de novo na próxima olhada
  }
  const partes = Math.ceil(b64.length / PEDACO);
  for (let i = 0; i < partes; i++) {
    const corpo = { loja: "_sistema", chave: "gvparte:" + gv.id + ":" + String(i).padStart(3, "0"), url: "", status: "parte",
                    dados: { b: b64.slice(i * PEDACO, (i + 1) * PEDACO) } };
    const r = await fetch(TABELA + "?on_conflict=chave", { method: "POST", body: JSON.stringify(corpo),
      headers: await cabecalhos({ Prefer: "resolution=merge-duplicates,return=minimal" }) });
    if (!r.ok && r.status !== 409) {
      await responder(gv.id, { status: "erro", erro: "Gemini: vídeo pronto, mas falhou o envio ao robô (parte " + i + ", " + r.status + ")" });
      await fechar();
      return;
    }
  }
  const dados = Object.assign({}, gv.dados, { partes, tamanho: b64.length });
  await responder(gv.id, { status: "pronto", dados });
  let { total = 0 } = await ler(["total"]);
  await guardar({ ultimo: "vídeo do Gemini: " + String(gv.dados.nome || "").slice(0, 40), ultimoQuando: Date.now(), total: total + 1,
                  estado: "Ligado. Vídeo do Gemini entregue ao robô." });
  await fechar();
}


// =============================================================================================
// MUSE (muse.ai, da Meta) — mesmo caminho do Gemini: nova conversa, foto do produto, pedido à skill
// "Drop Certo — Vídeos de Achados", espera o vídeo e devolve ao robô (o robô põe a voz Kokoro).
// =============================================================================================
// Conversa nova a cada vídeo (testado em 21/12/2026: a skill funciona em conversa nova e não mistura produtos).
// O robô pode mandar outra conversa em dados.conversa.
const MUSE = "https://muse.ai/thread/new";
const MUSE_LIMITE_MS = 25 * 60 * 1000;           // vídeo de 30 s (3 clipes) pode levar uns 10 a 15 min
const MUSE_ESTAVEL_MS = 90 * 1000;               // depois que o vídeo aparece, espera 90 s sem novidade (clipes extras)

// ---- Roda DENTRO do Muse: cola a foto, escreve o pedido e (se enviar) manda ----
async function naPaginaMuse(prompt, dataUrl, enviar) {
  const esperar = (ms) => new Promise((r) => setTimeout(r, ms));
  const visivel = (el) => { const r = el.getBoundingClientRect(); return r.width > 2 && r.height > 2; };
  const ate = async (fn, limite) => { const fim = Date.now() + limite; while (Date.now() < fim) { const v = fn(); if (v) return v; await esperar(300); } return null; };
  const caixa = await ate(() => [...document.querySelectorAll('textarea')].find(visivel), 30000);
  if (!caixa) return { erro: "não achei a caixa de mensagem do Muse (pediu login?)", etapa: "caixa", login: /login|entrar|signin/i.test(location.href) };
  // a "área" é o bloco em volta da caixa que contém os botões (anexar, ditar, enviar) — vale para qualquer idioma do Muse
  let area = caixa.parentElement;
  for (let i = 0; i < 7 && area.parentElement && area.querySelectorAll("button").length < 2; i++) area = area.parentElement;
  const rotulo = (b) => (b.getAttribute("aria-label") || b.title || b.innerText || "").trim();
  const botoes = () => [...area.querySelectorAll("button")].filter(visivel);
  const deRemover = () => botoes().filter((b) => /remov|remove|excluir|delete/i.test(rotulo(b)));
  await esperar(2500);                             // a conversa antiga termina de carregar
  const antes = [...document.querySelectorAll('[data-hatch-video-wrapper]')].map((v) => v.getAttribute("aria-label") || "");
  const escrever = (t) => {
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(caixa, t);
    caixa.dispatchEvent(new Event("input", { bubbles: true }));
  };
  const limpar = async () => { escrever(""); for (const b of deRemover()) { b.click(); await esperar(300); } };
  await limpar();
  await esperar(500);

  // 1) foto do produto: campo de arquivo; se não pegar, colar (Ctrl+V) ou arrastar
  const [cab, b64] = dataUrl.split(",");
  const bin = atob(b64), bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  const tipo = (cab.match(/data:([^;]+)/) || [])[1] || "image/jpeg";
  const arquivo = new File([bytes], "produto.jpg", { type: tipo });
  const transf = () => { const d = new DataTransfer(); d.items.add(arquivo); return d; };
  const nBotoes = botoes().length, imgsAntes = area.querySelectorAll("img").length;
  const temFoto = () => deRemover().length > 0 || botoes().length > nBotoes || area.querySelectorAll("img").length > imgsAntes;
  let foto = null;
  const campo = document.querySelector('input[type="file"]');
  if (campo) {
    campo.files = transf().files;
    campo.dispatchEvent(new Event("input", { bubbles: true }));
    campo.dispatchEvent(new Event("change", { bubbles: true }));
    foto = await ate(temFoto, 12000);
  }
  if (!foto) {
    caixa.focus();
    caixa.dispatchEvent(new ClipboardEvent("paste", { clipboardData: transf(), bubbles: true, cancelable: true }));
    foto = await ate(temFoto, 8000);
  }
  if (!foto) {
    for (const t of ["dragenter", "dragover", "drop"]) caixa.dispatchEvent(new DragEvent(t, { dataTransfer: transf(), bubbles: true, cancelable: true }));
    foto = await ate(temFoto, 8000);
  }
  if (!foto) return { erro: "o Muse não aceitou a foto do produto (botões na caixa: " + botoes().map(rotulo).join(" | ").slice(0, 120) + "; campo de arquivo: " + (campo ? "sim" : "não") + ")", etapa: "foto" };
  await esperar(4000);                             // tempo de a foto subir

  // 2) texto do pedido
  const comFoto = botoes();
  escrever(prompt);
  await esperar(900);
  if (!enviar) { setTimeout(() => { limpar(); }, 20000); return { ok: true, preparado: true }; }

  // 3) enviar: botão "Enviar"/"Send"; senão, o botão que apareceu depois de escrever; senão, Enter
  const botao = await ate(() => botoes().find((b) => /^(enviar|send)/i.test(rotulo(b)) && !b.disabled)
                              || botoes().find((b) => !comFoto.includes(b) && !b.disabled), 15000);
  if (botao) botao.click();
  else { caixa.focus(); for (const t of ["keydown", "keyup"]) caixa.dispatchEvent(new KeyboardEvent(t, { key: "Enter", code: "Enter", keyCode: 13, which: 13, bubbles: true, cancelable: true })); }
  const foi = await ate(() => !caixa.value.trim(), 20000);
  if (!foi) return { erro: "cliquei em enviar mas a mensagem não saiu", etapa: "enviar" };
  return { ok: true, antes };
}

// ---- Roda DENTRO do Muse: quantos vídeos já apareceram na conversa? ----
async function naPaginaMuseOlhar(marca, antes) {
  // só valem os vídeos DESTE pedido: os que vêm depois da nossa mensagem (marca) ou, se ela já saiu da tela, os que não existiam antes
  const todos = [...document.querySelectorAll('[data-hatch-video-wrapper]')];
  const meu = marca ? [...document.querySelectorAll("body *")].filter((e) => e.children.length === 0 && (e.textContent || "").includes(marca)).pop() : null;
  const novos = todos.filter((v) => meu ? !!(meu.compareDocumentPosition(v) & Node.DOCUMENT_POSITION_FOLLOWING)
                                        : !(antes || []).includes(v.getAttribute("aria-label") || ""));
  novos.forEach((v) => v.setAttribute("data-dc-novo", "1"));
  const area = document.querySelector('[role="region"]') || document.querySelector("main") || document.body;
  const texto = (area.innerText || "").replace(/\s+/g, " ").trim().slice(-500);
  return { n: novos.length, texto };
}

// ---- Roda DENTRO do Muse: abre cada vídeo, pega o mais longo (o juntado) e devolve o arquivo ----
async function naPaginaMuseBaixar() {
  const esperar = (ms) => new Promise((r) => setTimeout(r, ms));
  const fechar = async () => {
    const b = [...document.querySelectorAll('[role="dialog"] button')].find((x) => /^(fechar|close)$/i.test((x.getAttribute("aria-label") || "").trim()));
    if (b) b.click(); else document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    await esperar(800);
  };
  let melhor = null;
  for (const w of [...document.querySelectorAll('[data-hatch-video-wrapper][data-dc-novo]')]) {
    w.scrollIntoView({ block: "center" });
    await esperar(600);
    w.click();
    let v = null;
    for (let i = 0; i < 30 && !v; i++) {
      await esperar(500);
      v = [...document.querySelectorAll('[role="dialog"] video, video')].find((x) => x.getBoundingClientRect().width > 150 && x.duration > 1);
    }
    if (v && (!melhor || v.duration > melhor.duracao)) melhor = { src: v.currentSrc || v.src, duracao: v.duration, nome: w.getAttribute("aria-label") || "" };
    await fechar();
  }
  if (!melhor || !melhor.src) return { erro: "o vídeo apareceu mas não abriu" };
  try {
    const blob = await (await fetch(melhor.src)).blob();
    const b64 = await new Promise((ok, falha) => { const l = new FileReader(); l.onload = () => ok(String(l.result).split(",")[1] || ""); l.onerror = () => falha(l.error); l.readAsDataURL(blob); });
    return { b64, tipo: blob.type || "video/mp4", duracao: melhor.duracao, nome: melhor.nome.slice(0, 80) };
  } catch (e) { return { erro: "não consegui baixar o vídeo do Muse (" + String(e).slice(0, 80) + ")" }; }
}
// ---------------------------------------------------------------------------------------------

async function prepararMuse(d, enviar) {
  const dataUrl = await imagemComoDataUrl(d.imagem);
  const aba = await chrome.tabs.create({ url: d.conversa || MUSE, active: true });
  await esperarCarregar(aba.id, 45000);
  await dormir(6000);
  const atual = await chrome.tabs.get(aba.id);
  if (!/^https:\/\/muse\.ai\//.test(atual.url || "")) {
    try { await chrome.tabs.remove(aba.id); } catch (_) { /* já fechada */ }
    return { erro: "o Muse pediu login: entre na conta do Muse neste navegador", login: true };
  }
  let res;
  try {
    const [r] = await chrome.scripting.executeScript({ target: { tabId: aba.id }, func: naPaginaMuse, args: [d.prompt, dataUrl, !!enviar] });
    res = (r && r.result) || { erro: "a página do Muse não respondeu" };
  } catch (e) { res = { erro: String(e).slice(0, 160) }; }
  if (res.erro) { try { await chrome.tabs.remove(aba.id); } catch (_) { /* já fechada */ } }
  res.tabId = aba.id;
  return res;
}

// Já pedido: o vídeo do Muse ficou pronto? (chamado pela videoGemini quando o pedido é do Muse)
async function acompanharMuse(gv, fechar) {
  let olhar;
  try {
    const [r] = await chrome.scripting.executeScript({ target: { tabId: gv.tabId }, func: naPaginaMuseOlhar, args: [(gv.dados || {}).marca || "", gv.antes || []] });
    olhar = (r && r.result) || { n: 0, texto: "" };
  } catch (e) {
    await responder(gv.id, { status: "erro", erro: "Muse: a aba do vídeo foi fechada (" + String(e).slice(0, 80) + ")" });
    await fechar();
    return;
  }
  const minutos = Math.round((Date.now() - gv.inicio) / 60000);
  if (!olhar.n) {
    const recusa = /limite|atingiu|cota|amanh[ãa]|n[ãa]o (posso|consigo) (gerar|criar|fazer)|tente (de )?novo mais tarde|try again later/i.test(olhar.texto || "");
    if ((recusa && minutos >= 3) || Date.now() - gv.inicio > MUSE_LIMITE_MS) {
      await responder(gv.id, { status: "erro", erro: "Muse não entregou o vídeo em " + minutos + " min. Resposta: " + (olhar.texto || "(vazia)").slice(-300) });
      await fechar();
    } else {
      await guardar({ estado: "Muse: gerando o vídeo (" + minutos + " min)…" });
    }
    return;
  }
  // apareceu vídeo: espera ficar 90 s sem aparecer outro (ele pode mandar os clipes separados depois)
  if (olhar.n !== gv.nVideos) {
    gv.nVideos = olhar.n; gv.desde = Date.now();
    await guardar({ gv, estado: "Muse: " + olhar.n + " vídeo(s) na conversa, esperando terminar…" });
    return;
  }
  if (Date.now() - (gv.desde || 0) < MUSE_ESTAVEL_MS && Date.now() - gv.inicio < MUSE_LIMITE_MS) return;
  let res;
  try {
    const [r] = await chrome.scripting.executeScript({ target: { tabId: gv.tabId }, func: naPaginaMuseBaixar });
    res = (r && r.result) || { erro: "a página do Muse não respondeu" };
  } catch (e) { res = { erro: String(e).slice(0, 120) }; }
  if (!res.b64 || res.b64.length < 20000) {
    gv.tentativas = (gv.tentativas || 0) + 1;
    if (gv.tentativas >= 3) {
      await responder(gv.id, { status: "erro", erro: "Muse: " + (res.erro || "arquivo vazio") });
      await fechar();
    } else { await guardar({ gv }); }
    return;
  }
  await entregarVideo(gv, res.b64, { gerador: "muse", duracao: res.duracao, arquivo: res.nome }, fechar, "Muse");
}

// Manda o vídeo ao robô em pedaços (serve para o Gemini e para o Muse)
async function entregarVideo(gv, b64, extra, fechar, quem) {
  const partes = Math.ceil(b64.length / PEDACO);
  for (let i = 0; i < partes; i++) {
    const corpo = { loja: "_sistema", chave: "gvparte:" + gv.id + ":" + String(i).padStart(3, "0"), url: "", status: "parte",
                    dados: { b: b64.slice(i * PEDACO, (i + 1) * PEDACO) } };
    const r = await fetch(TABELA + "?on_conflict=chave", { method: "POST", body: JSON.stringify(corpo),
      headers: await cabecalhos({ Prefer: "resolution=merge-duplicates,return=minimal" }) });
    if (!r.ok && r.status !== 409) {
      await responder(gv.id, { status: "erro", erro: quem + ": vídeo pronto, mas falhou o envio ao robô (parte " + i + ", " + r.status + ")" });
      await fechar();
      return;
    }
  }
  const dados = Object.assign({}, gv.dados, extra || {}, { partes, tamanho: b64.length });
  await responder(gv.id, { status: "pronto", dados });
  let { total = 0 } = await ler(["total"]);
  await guardar({ ultimo: "vídeo do " + quem + ": " + String(gv.dados.nome || "").slice(0, 40), ultimoQuando: Date.now(), total: total + 1,
                  estado: "Ligado. Vídeo do " + quem + " entregue ao robô." });
  await fechar();
}


// =============================================================================================
// WHATSAPP — publica no SEU canal pelo WhatsApp Web deste navegador (você conecta pelo QR code).
// Caminho: ícone "Canais" → canal pelo nome → cola a foto → escreve a legenda → enviar.
// =============================================================================================
const WHATSAPP = "https://web.whatsapp.com/";
const CANAL_WA_PADRAO = "CertoDrop";

// ---- Roda DENTRO do WhatsApp Web ----
async function naPaginaWhatsApp(canal, texto, dataUrl, enviar) {
  const esperar = (ms) => new Promise((r) => setTimeout(r, ms));
  const visivel = (el) => { const r = el.getBoundingClientRect(); return r.width > 2 && r.height > 2; };
  const ate = async (fn, limite) => { const fim = Date.now() + limite; while (Date.now() < fim) { const v = fn(); if (v) return v; await esperar(350); } return null; };
  const clicar = (el) => { for (const t of ["pointerdown", "mousedown", "pointerup", "mouseup", "click"]) el.dispatchEvent(new MouseEvent(t, { bubbles: true, cancelable: true, view: window })); };
  const rotulo = (e) => ((e.getAttribute("aria-label") || "") + " " + (e.getAttribute("title") || "") + " " + (e.getAttribute("data-icon") || "")).trim();
  const colarTexto = (caixa, t) => {
    caixa.focus();
    const d = new DataTransfer(); d.setData("text/plain", t);
    caixa.dispatchEvent(new ClipboardEvent("paste", { clipboardData: d, bubbles: true, cancelable: true }));
  };

  // 0) carregou? (QR code = precisa conectar o celular)
  const pronto = await ate(() => {
    if (document.querySelector('canvas[aria-label*="QR" i], [data-ref] canvas')) return "qr";
    const usarAqui = [...document.querySelectorAll("button, [role='button']")].filter(visivel).find((b) => /^(usar aqui|use here)$/i.test((b.innerText || "").trim()));
    if (usarAqui) { clicar(usarAqui); return null; }
    return [...document.querySelectorAll("button, [role='button'], [role='tab'], [data-navbar-item-index]")].filter(visivel).find((b) => /^(canais|channels)\b/i.test(rotulo(b))) ? "ok" : null;
  }, 60000);
  if (pronto === "qr") return { login: true, erro: "o WhatsApp pediu o QR code: conecte o celular neste navegador (web.whatsapp.com)", etapa: "login" };
  if (!pronto) return { erro: "o WhatsApp Web não terminou de carregar", etapa: "carregar" };

  // 0b) sobrou uma prévia aberta de uma tentativa anterior? recarrega a página para começar limpo
  if ([...document.querySelectorAll('#main [contenteditable="true"], [contenteditable="true"]')].filter(visivel)
        .some((e) => !e.closest("#main footer") && !e.closest("#side") && !e.closest("#pane-side") && e.closest("#main, [role='dialog'], #app") && /legenda|caption/i.test((e.getAttribute("aria-label") || "") + (e.getAttribute("aria-placeholder") || "") + (e.getAttribute("data-placeholder") || "")))) {
    return { recarregar: true, erro: "havia uma prévia aberta", etapa: "limpeza" };
  }

  // 1) aba Canais
  const titulo = () => [...document.querySelectorAll("header h1, header [role='heading'], h1")].filter(visivel).some((h) => /^(canais|channels)$/i.test((h.innerText || "").trim()));
  if (!titulo()) {
    const botao = [...document.querySelectorAll("button, [role='button'], [role='tab'], [data-navbar-item-index]")].filter(visivel).find((b) => /^(canais|channels)\b/i.test(rotulo(b)));
    clicar(botao);
    await ate(titulo, 8000);
  }

  // 2) o canal, pelo nome exato
  const noTopo = () => { const h = document.querySelector("#main header"); return !!h && (h.innerText || "").toLowerCase().includes(canal.toLowerCase()); };
  if (!noTopo()) {
    const acharItem = () => [...document.querySelectorAll('#pane-side span[title], [role="listitem"] span[title], [role="row"] span[title], span[title]')]
      .filter(visivel).find((e) => (e.getAttribute("title") || "").trim().toLowerCase() === canal.toLowerCase() && !e.closest("#main"));
    let item = await ate(acharItem, 8000);
    if (!item) {            // o canal desceu na lista (outros postaram depois) e saiu da parte visível: procura pelo nome
      const busca = [...document.querySelectorAll('[contenteditable="true"], input[type="text"], input:not([type])')].filter(visivel)
        .find((e) => !e.closest("#main") && /pesquisar|search|buscar/i.test((e.getAttribute("aria-label") || "") + " " + (e.getAttribute("placeholder") || "") + " " + (e.getAttribute("aria-placeholder") || "") + " " + (e.getAttribute("title") || "")));
      if (busca) {
        busca.focus();
        if (busca.isContentEditable) document.execCommand("insertText", false, canal);
        else { const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set; set.call(busca, canal); busca.dispatchEvent(new Event("input", { bubbles: true })); }
        item = await ate(acharItem, 10000);
      }
    }
    if (!item) return { erro: "não achei o canal \"" + canal + "\" na lista de Canais", etapa: "canal" };
    let alvo = item;
    for (let i = 0; i < 6 && alvo && !noTopo(); i++) { clicar(alvo); await esperar(900); alvo = alvo.parentElement; }
  }
  if (!noTopo()) return { erro: "cliquei no canal \"" + canal + "\" mas ele não abriu", etapa: "canal" };

  // 3) caixa "Digite uma atualização"
  const caixaBase = () => [...document.querySelectorAll('#main footer [contenteditable="true"], #main [contenteditable="true"][role="textbox"]')].filter(visivel)[0];
  const caixa = await ate(caixaBase, 12000);
  if (!caixa) return { erro: "não achei a caixa de escrever do canal (você é administrador dele?)", etapa: "caixa" };

  let ondeEscrever = caixa;
  if (dataUrl) {                                   // 4) foto: cola como Ctrl+V → abre a prévia com "Adicione uma legenda"
    const blob = await (await fetch(dataUrl)).blob();
    const arquivo = new File([blob], "produto.jpg", { type: blob.type || "image/jpeg" });
    const d = new DataTransfer(); d.items.add(arquivo);
    caixa.focus();
    caixa.dispatchEvent(new ClipboardEvent("paste", { clipboardData: d, bubbles: true, cancelable: true }));
    const legenda = await ate(() => [...document.querySelectorAll('[contenteditable="true"]')].filter(visivel)
      .find((e) => e !== caixa && !caixa.contains(e) && !e.closest("#main footer")), 12000);
    if (!legenda) return { erro: "colei a foto mas a prévia com a legenda não abriu", etapa: "foto" };
    ondeEscrever = legenda;
    await esperar(1200);
  }

  // 5) texto (colado, para manter as quebras de linha)
  colarTexto(ondeEscrever, texto);
  await esperar(900);
  const primeira = texto.split("\n")[0].trim().slice(0, 18).toLowerCase();
  if (primeira && !(ondeEscrever.innerText || "").toLowerCase().includes(primeira)) {
    ondeEscrever.focus();
    document.execCommand("insertText", false, texto.replace(/\n+/g, " · "));   // plano B: numa linha só
    await esperar(600);
    if (!(ondeEscrever.innerText || "").toLowerCase().includes(primeira)) return { erro: "não consegui escrever o texto na caixa", etapa: "texto" };
  }
  if (!enviar) return { ok: true, preparado: true };

  // 6) enviar
  // O botão verde redondo. O WhatsApp muda os nomes internos com frequência, então procura de quatro jeitos:
  // pelo rótulo, pelo ícone, pela cor/forma (verde, redondo, embaixo à direita) e, por fim, Enter na legenda.
  const candidatos = () => [...document.querySelectorAll("button, [role='button']")].filter(visivel);
  const porRotulo = () => candidatos().filter((b) => /^(enviar|send)\b/i.test((b.getAttribute("aria-label") || b.getAttribute("title") || "").trim())).pop();
  const porIcone = () => [...document.querySelectorAll('[data-icon*="send" i], svg title')].filter((e) => e.tagName.toLowerCase() !== "title" || /send/i.test(e.textContent || ""))
    .map((e) => e.closest("button, [role='button']")).filter((b) => b && visivel(b)).pop();
  const porCor = () => candidatos().filter((b) => {
    const r = b.getBoundingClientRect(), c = getComputedStyle(b).backgroundColor.match(/\d+/g) || [];
    const [vr, vg, vb] = c.map(Number);
    return r.width >= 36 && r.width <= 90 && Math.abs(r.width - r.height) < 8 && vg > 130 && vg > vr + 40 && vg > vb + 20 && r.top > innerHeight * 0.55;
  }).sort((x, y) => (x.getBoundingClientRect().left + x.getBoundingClientRect().top) - (y.getBoundingClientRect().left + y.getBoundingClientRect().top)).pop();
  const botaoEnviar = () => porRotulo() || porIcone() || porCor();
  const saiu = () => !document.body.contains(ondeEscrever) || !(ondeEscrever.innerText || "").trim();
  const b = await ate(botaoEnviar, 10000);
  if (b) { clicar(b); await esperar(1500); }
  if (!saiu()) {                                   // Enter na legenda, como no teclado
    ondeEscrever.focus();
    for (const t of ["keydown", "keypress", "keyup"]) ondeEscrever.dispatchEvent(new KeyboardEvent(t, { key: "Enter", code: "Enter", keyCode: 13, which: 13, bubbles: true, cancelable: true }));
  }
  const foi = await ate(saiu, 20000);
  if (!foi) return { erro: (b ? "cliquei no botão de enviar" : "não achei o botão de enviar") + " e o Enter também não mandou a mensagem", etapa: "enviar" };
  await esperar(2500);
  return { ok: true };
}
// ---------------------------------------------------------------------------------------------

// Espera a vez na aba e, depois de publicar, devolve o WhatsApp ao canal que o vigia de gift cards observa
async function publicarWhatsApp(canal, texto, imagem, enviar) {
  try { return await naVezDoWhatsApp(() => publicarNaAba(canal, texto, imagem, enviar)); }
  finally { if (enviar) vigiarNaVez(); }
}

async function publicarNaAba(canal, texto, imagem, enviar) {
  if (!texto.trim()) return { erro: "pedido sem texto", etapa: "início" };
  let dataUrl = "";
  if (imagem) { try { dataUrl = await imagemComoDataUrl(imagem); } catch (_) { dataUrl = ""; } }   // sem foto, vai só o texto
  // A aba do WhatsApp fica aberta dias seguidos; com pouca memória ela pode travar ("Ai, que droga!") ou ficar numa
  // página de erro, e aí o Chrome não deixa a extensão entrar ("Cannot access contents of the page").
  // Nesse caso: recarrega; se continuar, fecha e abre uma aba nova (a sessão do WhatsApp continua conectada).
  const abrirNova = async () => {
    const nova = await chrome.tabs.create({ url: WHATSAPP, active: true });
    await esperarCarregar(nova.id, 60000); await dormir(8000);
    return nova;
  };
  const abertas = await chrome.tabs.query({ url: "https://web.whatsapp.com/*" });
  for (const extra of abertas.slice(1)) { try { await chrome.tabs.remove(extra.id); } catch (_) { /* já fechada */ } }   // só uma aba
  let aba = abertas[0];
  if (aba) { await chrome.tabs.update(aba.id, { active: true }); }
  else { aba = await abrirNova(); }
  const rodar = async () => {
    const [r] = await chrome.scripting.executeScript({ target: { tabId: aba.id }, func: naPaginaWhatsApp, args: [canal, texto, dataUrl, !!enviar] });
    return (r && r.result) || { erro: "o WhatsApp Web não respondeu" };
  };
  const travada = (e) => /cannot access|frame with id|no tab with id|tab was closed|error page|crashed/i.test(String(e));
  let res;
  try { res = await rodar(); }
  catch (e) {
    if (!travada(e)) return { erro: String(e).slice(0, 160) };
    try { await chrome.tabs.reload(aba.id); await esperarCarregar(aba.id, 60000); await dormir(8000); res = await rodar(); }
    catch (e2) {
      try { await chrome.tabs.remove(aba.id); } catch (_) { /* já fechada */ }
      try { aba = await abrirNova(); res = await rodar(); }
      catch (e3) { return { erro: "a aba do WhatsApp travou e não voltou nem recarregando nem abrindo de novo: " + String(e3).slice(0, 120), etapa: "aba" }; }
    }
  }
  try {
    if (res.recarregar) {                           // sobra de tentativa anterior: recarrega e tenta uma vez
      await chrome.tabs.reload(aba.id);
      await esperarCarregar(aba.id, 60000);
      await dormir(6000);
      res = await rodar();
    }
    if (enviar && !res.ok && res.etapa === "enviar") { try { await chrome.tabs.reload(aba.id); } catch (_) { /* segue */ } }   // não deixa rascunho preso
    return res;
  } catch (e) { return { erro: String(e).slice(0, 160) }; }
  // a aba do WhatsApp fica aberta de propósito: abrir de novo a cada mensagem chama atenção e demora
}
