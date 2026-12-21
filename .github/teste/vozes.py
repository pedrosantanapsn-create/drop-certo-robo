import base64, json, os, subprocess, time, wave
from pathlib import Path
import requests

FALAS = [  # (início em segundos, texto) — acompanha as cenas do vídeo de teste
    (0.25, "Olha o que eu achei!"),
    (4.6, "Notebook gamer, pra quem joga e estuda."),
    (10.2, "Teclado RGB colorido!"),
    (14.9, "Teclado numérico,"),
    (17.9, "e tela grande."),
    (22.4, "Tudo isso por só três mil e quinhentos reais!"),
    (26.9, "Link na bio, dropcerto ponto tech!"),
]
SAIDA = Path("vozes"); SAIDA.mkdir(exist_ok=True)
(SAIDA / "falas.json").write_text(json.dumps(FALAS, ensure_ascii=False))

# --- Kokoro (o que o robô usa hoje)
if os.environ.get("SO_GEMINI"):
    k=None
else:
  pass
import soundfile as sf
from kokoro_onnx import Kokoro
k = Kokoro("modelos/kokoro-v1.0.onnx", "modelos/voices-v1.0.bin") if not os.environ.get("SO_GEMINI") else None
for voz in (() if k is None else ("pm_santa", "pf_dora")):
    for i, (_, t) in enumerate(FALAS):
        a, taxa = k.create(t, voice=voz, speed=1.15, lang="pt-br")
        sf.write(f"vozes/kokoro_{voz}_{i}.wav", a, taxa)
print("::warning::Kokoro ok")

# --- Gemini TTS
chave = os.environ["GEMINI_API_KEY"]
ESTILO = ("Fale em português do Brasil, como um jovem animado mostrando um achado incrível para um amigo, "
          "ritmo rápido, sorrindo, energia de vídeo de TikTok: ")
modelos = ["gemini-2.5-flash-preview-tts", "gemini-2.5-flash-tts", "gemini-2.5-pro-preview-tts"]
def falar(texto, voz):
    global modelos
    for m in list(modelos):
        for tentativa in range(4):
            r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent",
                headers={"x-goog-api-key": chave, "Content-Type": "application/json"}, timeout=90,
                json={"contents": [{"parts": [{"text": ESTILO + texto}]}],
                      "generationConfig": {"responseModalities": ["AUDIO"], "speechConfig": {
                          "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voz}}}}})
            if r.status_code == 429:
                time.sleep(25 + 10 * tentativa); continue
            if r.status_code == 404:
                break
            if r.ok:
                try:
                    dado = r.json()["candidates"][0]["content"]["parts"][0]["inlineData"]["data"]
                except (KeyError, IndexError):
                    print(f"::warning::sem áudio ({texto}): {json.dumps(r.json())[:200]}")
                    time.sleep(5); continue
                modelos = [m] + [x for x in modelos if x != m]
                return base64.b64decode(dado), m
            print(f"::warning::{m} {r.status_code} {r.text[:160]}"); break
    raise RuntimeError("Gemini TTS indisponível")
for voz in ("Puck",):
    try:
        for i, (_, t) in enumerate(FALAS):
            pcm, m = falar(t, voz)
            with wave.open(f"vozes/gemini_{voz}_{i}.wav", "wb") as w:
                w.setnchannels(1); w.setsampwidth(2); w.setframerate(24000); w.writeframes(pcm)
            time.sleep(7)
        print(f"::warning::Gemini {voz} ok ({m})")
    except Exception as e:
        print(f"::warning::Gemini {voz} falhou: {str(e)[:150]}")
