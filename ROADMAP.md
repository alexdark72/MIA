# MIA — roadmap

MIA is a fork of the MIT-licensed JARVIS desktop assistant (original: RustamovAkrom/JARVIS).

## Fase 1 — fatta
- Nome MIA nei testi visibili, nel prompt e nei default (identificatori interni e cartella dati invariati per non perdere impostazioni).
- Grafica centrale: ritratto di MIA (`assets/images/mia.png`), stile HUD `mia` di default, alone che segue stato e voce.
- Wake word "MIA" offline, sempre in ascolto (`core/wake_keyword.py`, Vosk con grammatica ristretta). `openwakeword` resta come alternativa.
- LLM: Gemini, LM Studio, Ollama, llama.cpp ecc. già disponibili dal pannello provider.

## Fase 2 — da fare
- Memoria semantica: embeddings da LM Studio (`/v1/embeddings`), archivio vettoriale locale (SQLite), recupero dei ricordi rilevanti ad ogni turno.
- Voce più naturale: motore locale (Piper/Kokoro) e Edge TTS con scelta in impostazioni, frasi in streaming.

## Fase 3 — da fare
- Domotica: Home Assistant (REST/WebSocket) con conferma per le azioni sensibili.
- Skill: MIA scrive nuove skill (plugin) in una cartella isolata, le testa e le attiva solo dopo approvazione.
- Apprendimento: preferenze e correzioni salvate in memoria; nessun riaddestramento dei pesi del modello.

## Fase 4 — da fare
- Riconoscimento facciale: il plugin `face_activation` usa già SFace/YuNet; estenderlo a saluto personalizzato e profili utente.
- Programmazione: rafforzare `dev_agent` con esecuzione in sandbox e test automatici.
