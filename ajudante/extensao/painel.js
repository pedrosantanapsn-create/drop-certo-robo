const el = (id) => document.getElementById(id);

async function mostrar() {
  const d = await chrome.storage.local.get(["estado", "senha", "ultimo", "ultimoQuando", "total", "ultimoErro", "ultimoErroQuando"]);
  el("estado").textContent = d.estado || (d.senha ? "Ligado. Esperando a primeira olhada (até 1 minuto)." : "Falta colar a senha do ajudante.");
  const linhas = [];
  if (d.total) linhas.push("Links gerados: " + d.total);
  if (d.ultimo) linhas.push("Último: " + d.ultimo + " (" + new Date(d.ultimoQuando).toLocaleString("pt-BR") + ")");
  if (d.ultimoErro) linhas.push("Último erro: " + d.ultimoErro + " (" + new Date(d.ultimoErroQuando).toLocaleString("pt-BR") + ")");
  el("resumo").textContent = linhas.join("\n") || "Nenhum link gerado ainda.";
  el("resumo").style.whiteSpace = "pre-wrap";
  if (d.senha) el("senha").placeholder = "Senha já salva (cole outra para trocar)";
}

el("salvar").addEventListener("click", async () => {
  const senha = el("senha").value.trim();
  if (senha.length < 20) { el("estado").textContent = "Essa senha parece incompleta."; return; }
  await chrome.storage.local.set({ senha, estado: "Senha salva. Conferindo…" });
  el("senha").value = "";
  chrome.runtime.sendMessage({ tipo: "agora" }, () => mostrar());
});

el("testar").addEventListener("click", () => {
  const url = el("url").value.trim();
  if (!/^https?:\/\/[^ ]*mercadoli[bv]re\.com/i.test(url)) {
    el("teste").hidden = false; el("teste").textContent = "Cole o endereço de um produto do Mercado Livre."; return;
  }
  el("teste").hidden = false;
  el("teste").textContent = "Gerando… (abre uma aba e fecha sozinho; leva uns 15 segundos)";
  chrome.runtime.sendMessage({ tipo: "testar", url }, (r) => {
    el("teste").textContent = r && r.link ? "DEU CERTO! Seu link: " + r.link
      : "Não consegui: " + ((r && r.erro) || "sem resposta") + "\nTire um print desta janela e mande para o Claude.";
    el("teste").style.whiteSpace = "pre-wrap";
  });
});

function testarBusca(loja, base) {
  const termo = el("busca").value.trim();
  const caixa = el("testeBusca");
  caixa.hidden = false; caixa.style.whiteSpace = "pre-wrap";
  if (!termo) { caixa.textContent = "Escreva o que procurar."; return; }
  caixa.textContent = "Buscando… (abre uma aba e fecha sozinho)";
  chrome.runtime.sendMessage({ tipo: "testarBusca", loja, url: base + encodeURIComponent(termo) }, (r) => {
    if (r && r.itens && r.itens.length) {
      caixa.textContent = "DEU CERTO! " + r.itens.length + " produtos. Os 3 primeiros:\n" +
        r.itens.slice(0, 3).map((i) => "• " + i.nome.slice(0, 60) + " — R$ " + i.preco).join("\n");
    } else {
      caixa.textContent = "Não consegui: " + ((r && r.erro) || "sem resposta") + "\n" + ((r && r.amostra) || "") +
        "\nTire um print desta janela e mande para o Claude.";
    }
  });
}
el("buscaTera").addEventListener("click", () => testarBusca("busca_terabyte", "https://www.terabyteshop.com.br/busca?str="));
el("buscaAmz").addEventListener("click", () => testarBusca("busca_amazon", "https://www.amazon.com.br/s?k="));

function testarCupons(url) {
  const caixa = el("testeCupons");
  caixa.hidden = false; caixa.style.whiteSpace = "pre-wrap";
  caixa.textContent = "Lendo… (abre uma aba e fecha sozinho)";
  chrome.runtime.sendMessage({ tipo: "testarCupons", url }, (r) => {
    if (r && r.itens && r.itens.length) {
      caixa.textContent = "DEU CERTO! " + r.itens.length + " cupons. Os 3 primeiros:\n" +
        r.itens.slice(0, 3).map((i) => "• " + i.replace(/\n+/g, " · ").slice(0, 110)).join("\n");
    } else if (r && r.login) {
      caixa.textContent = "A loja pediu login. Entre na sua conta neste navegador e teste de novo.";
    } else if (r && r.texto) {
      caixa.textContent = "Li a página, mas sem separar os cupons (o robô tenta pelo texto):\n" + r.texto.slice(0, 300) +
        "\nTire um print desta janela e mande para o Claude.";
    } else {
      caixa.textContent = "Não consegui: " + ((r && r.erro) || "sem resposta") + "\n" + ((r && r.amostra) || "") +
        "\nTire um print desta janela e mande para o Claude.";
    }
  });
}
el("cuponsTera").addEventListener("click", () => testarCupons("https://www.terabyteshop.com.br/cupons"));
el("cuponsMl").addEventListener("click", () => testarCupons("https://www.mercadolivre.com.br/cupons"));

mostrar();

el("gemini").addEventListener("click", () => {
  el("estado").textContent = "Abrindo o Gemini e preparando (uns 30 segundos)…";
  chrome.runtime.sendMessage({ tipo: "testarGemini" }, (r) => {
    el("estado").textContent = r && r.ok
      ? "DEU CERTO: a habilidade, a foto e o texto estão na caixa do Gemini (aba aberta). Não enviei — feche a aba."
      : "Gemini: " + ((r && r.erro) || "sem resposta") + (r && r.etapa ? " [etapa: " + r.etapa + "]" : "");
  });
});

el("whats").addEventListener("click", () => {
  el("estado").textContent = "Abrindo o WhatsApp Web e preparando (até 1 minuto)…";
  chrome.runtime.sendMessage({ tipo: "testarWhatsApp", canal: el("canalWa").value.trim() }, (r) => {
    el("estado").textContent = r && r.ok ? "DEU CERTO: foto e texto prontos no canal (não enviei)."
      : "WhatsApp: " + ((r && r.erro) || "sem resposta") + (r && r.etapa ? " [etapa: " + r.etapa + "]" : "");
  });
});

el("muse").addEventListener("click", () => {
  el("estado").textContent = "Abrindo o Muse e preparando (uns 30 segundos)…";
  chrome.runtime.sendMessage({ tipo: "testarMuse" }, (r) => {
    el("estado").textContent = r && r.ok
      ? "DEU CERTO: a foto e o texto estão na caixa do Muse (aba aberta). Não enviei — feche a aba."
      : "Muse: " + ((r && r.erro) || "sem resposta") + (r && r.etapa ? " [etapa: " + r.etapa + "]" : "");
  });
});

// ---- Vigia de gift cards ----
async function mostrarGift() {
  const d = await chrome.storage.local.get(["giftLigado", "giftResgatar", "giftResgatarXbox", "giftCanal", "giftEstado"]);
  el("giftCanal").value = d.giftCanal || "Suetam";
  el("giftLigado").checked = !!d.giftLigado;
  el("giftResgatar").checked = !!d.giftResgatar;
  el("giftResgatarXbox").checked = !!d.giftResgatarXbox;
  if (d.giftEstado) { el("giftEstado").hidden = false; el("giftEstado").textContent = d.giftEstado; }
}
function pedirGift(msg, aviso) {
  el("giftEstado").hidden = false;
  el("giftEstado").textContent = aviso;
  chrome.runtime.sendMessage(msg, () => mostrarGift());
}
el("giftSalvar").addEventListener("click", () => {
  if ((el("giftResgatar").checked || el("giftResgatarXbox").checked) && !el("giftLigado").checked) {
    el("giftEstado").hidden = false; el("giftEstado").textContent = "Para resgatar sozinho, ligue também o aviso."; return;
  }
  pedirGift({ tipo: "giftSalvar", canal: el("giftCanal").value, ligado: el("giftLigado").checked, resgatar: el("giftResgatar").checked, resgatarXbox: el("giftResgatarXbox").checked },
            el("giftLigado").checked ? "Salvo. Abrindo o canal (até 1 minuto)…" : "Desligando…");
});
el("giftTestar").addEventListener("click", () => pedirGift({ tipo: "testarGift" }, "Lendo a última foto do canal (até 1 minuto)…"));
el("giftEpic").addEventListener("click", () => pedirGift({ tipo: "testarLoja", loja: "epic" }, "Abrindo a página da Epic, sem enviar nada…"));
el("giftXbox").addEventListener("click", () => pedirGift({ tipo: "testarLoja", loja: "xbox" }, "Abrindo a página do Xbox, sem enviar nada…"));
mostrarGift();
