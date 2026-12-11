# MIA — roadmap

MIA is a fork of the MIT-licensed JARVIS desktop assistant (original: RustamovAkrom/JARVIS).

## Fase 1 — fatta
- Nome MIA nei testi visibili, nel prompt e nei default (identificatori interni e cartella dati invariati per non perdere impostazioni).
- Grafica centrale: ritratto di MIA (`assets/images/mia.png`), stile HUD `mia` di default, alone che segue stato e voce.
- Wake word "MIA" offline, sempre in ascolto (`core/wake_keyword.py`, Vosk con grammatica ristretta). `openwakeword` resta come alternativa.
- LLM: Gemini, LM Studio, Ollama, llama.cpp ecc. già disponibili dal pannello provider.

## Grafica "MIA OS" — fatta
- Il centro della finestra è ora un cruscotto (`gui/app/mia_dashboard.py`): orologio e uptime, titolo MIA OS, motore attivo, CPU, memoria, dischi, rete, meteo, registro attività, processi, apprendimento (livello calcolato da ricordi, skill e indice semantico), voce e volto, attorno al nucleo neurale.
- La barra in alto della finestra (titolo, pulsanti, orologio), la chat a destra e il pannello di sistema a sinistra sono rimasti com'erano.
- Il ritratto di MIA è nel nucleo con anelli rotanti. Il volto si muove (`gui/app/mia_face.py`): la bocca segue la voce, ammiccamento ogni pochi secondi, leggera oscillazione. È una deformazione 2D di una sola immagine, volutamente discreta.
- Le colonne laterali del cruscotto si ritirano quando lo spazio è poco: per vederle tutte nascondi il pannello di sistema o la chat (pulsanti in alto a destra) o usa il tutto schermo (F11).
- Meteo: doppio clic sul riquadro per impostare la città (dati Open-Meteo). Per tornare all'HUD semplice imposta `"mia_dashboard": false` nel file di configurazione.

## Voce femminile e apprendimento — fatto
- **Voce**: con Gemini Live la voce predefinita è ora **Kore** (femminile), con **Aoede** subito dopo; nei menu ogni voce indica il genere. Chi aveva ancora la vecchia voce predefinita (Charon, maschile) viene spostato su Kore una sola volta; dopo, ogni scelta viene rispettata. Con i motori locali: Edge TTS parte con Elsa (femminile) e per Piper conviene scegliere una voce `it_IT-paola…`.
- **Nota**: Google ha un problema aperto per cui Kore ogni tanto suona maschile su `gemini-3.8-live` (nessuna soluzione ufficiale). Se capita, prova Aoede, oppure usa un motore a pipeline con Edge TTS.
- **Apprendimento**: il livello ora sale con l'uso. Contano le frasi dette o scritte a MIA, le azioni riuscite, le abilità diverse usate almeno una volta e i ricordi salvati (`memory/learning_stats.py`, salvato in `memory/learning.json`).

## Fase 2 — fatta
- **Memoria semantica** (`memory/semantic.py`): ogni ricordo salvato viene trasformato in embedding da LM Studio e archiviato in SQLite (`memory/semantic.db`). Il richiamo (`recall_memory`) cerca per significato, quindi "assicurazione" trova "polizza auto". Se LM Studio è spento o non ha un modello di embedding, MIA usa la ricerca per parole di prima, senza errori.
  - Setup: in LM Studio scarica e carica un modello di embedding (per esempio `nomic-embed-text-v1.5`) e avvia il server locale (porta 1234). Il modello viene riconosciuto da solo.
  - Opzioni nel file di configurazione: `semantic_memory_enabled` (true/false), `embeddings_base_url`, `embeddings_model`.
- **Voce**: nuovo provider **Edge TTS** (`providers/tts_edge.py`), voci italiane naturali (Elsa, Isabella, Diego), gratuito ma online. **Piper** resta l'opzione locale e privata. Si sceglie dal pannello "AI mode" → voce. Nota: questi motori si usano con i motori a pipeline (per esempio LM Studio). Con Gemini Live la voce è quella di Gemini.

## Fase 3 — fatta
- **Domotica — fatta**: plugin `homeassistant_control` (`plugins/homeassistant_control.py`).
  - Impostazioni (pannello plugin → HOME ASSISTANT): indirizzo (es. `http://homeassistant.local:8123`) e token di accesso a lunga durata (Home Assistant → profilo → Sicurezza → Token di accesso a lunga durata). Poi premi CONNECT & TEST.
  - Comandi: accendi/spegni, luminosità, colore, tapparelle, termostato, scene, script, serrature, stato di qualsiasi dispositivo, elenco dispositivi. I dispositivi si trovano dal nome detto a voce.
  - Sicurezza: il token è cifrato (DPAPI su Windows, AES altrove); serrature, allarmi e portoni/garage chiedono una conferma a schermo che il modello non può premere (si può disattivare nelle impostazioni).
  - Nota: il vecchio plugin `home_assistant` in realtà controlla luci Tuya, nonostante il nome; è rimasto invariato.
- **Skill scritte da MIA — fatto** (`core/skill_forge.py`, plugin `skill_builder`): "crea una skill che…" → MIA scrive un plugin, lo controlla (chiamate vietate come subprocess/eval/cancellazioni) e lo prova in un processo separato (tempo limite, cartella temporanea, niente segreti nell'ambiente). Resta **in attesa** in `skills_pending`; diventa attivo solo se premi CONFERMA sull'HUD (pulsante che il modello non può premere), con un riepilogo che dice se usa internet o scrive file. Si carica al prossimo avvio. Le skill create da MIA contano nel quadrante APPRENDIMENTO. Limite: i controlli riducono il rischio ma non sono una sandbox perfetta, quindi leggi il riepilogo prima di confermare.
- **Preferenze e correzioni — fatto** (`memory/feedback.py`, plugin `teach_rule`): frasi esplicite come "da ora in poi rispondimi breve", "non chiamarmi signore", "preferisco…", "from now on…" diventano **regole** nella categoria `corrections` della memoria. Le regole stanno in cima a ogni prompt, quindi MIA le segue anche nelle sessioni future. Il riconoscimento automatico è prudente (domande e frasi con "se" non contano); per i casi dubbi il modello usa `teach_rule`. Ogni regola appare nel registro ("Ho imparato: …") e nel pannello Memoria ("Regole insegnate"), dove si può eliminare. Nessun riaddestramento dei pesi.

## Fase 4 — fatta (camera e modelli da provare sul tuo PC)
- **MIA si riprogramma** (`core/self_patch.py`, plugin `self_programmer`): "migliora/correggi te stessa". Il modello propone modifiche esatte (cerca/sostituisci, mai file riscritti), che vengono provate su una **copia** del programma (compilazione + test correlati in un processo separato). La modifica resta in attesa; si applica solo se premi CONFERMA sull'HUD, dopo aver salvato i file originali. Si può **annullare** (rollback). Non può modificare i file che ti tengono al comando: il cancello di conferma, la fucina delle skill, il deposito dei segreti e gli strumenti collegati. Ha effetto al riavvio. Limite: i test dimostrano che il codice compila e che quanto coperto funziona ancora, non che la modifica sia buona: leggi il riepilogo.
- **Volti e saluto personalizzato** (`core/face_profiles.py`, plugin `face_profiles`): più persone con nome e saluto ("Buongiorno Marco!"), stessi modelli YuNet/SFace del blocco schermo, dati cifrati e solo su questo computer. Non indovina se due volti si somigliano. Comodità, non sicurezza (una foto può ingannarlo). I modelli si scaricano dalle impostazioni del blocco schermo.
- **Sandbox per la programmazione** (`core/sandbox.py`, usata da `dev_agent`): ogni progetto ha il suo ambiente virtuale `.venv` (i pacchetti non toccano il Python di MIA); si installano solo **nomi di pacchetti** (niente URL, percorsi o opzioni di pip); il programma gira senza chiavi o token di MIA nell'ambiente, con una cartella home dentro il progetto, tempo limite (a scadenza viene fermato anche ciò che ha avviato), output limitato e, su Linux/macOS, limiti di CPU/memoria/dimensione file; comandi distruttivi (rm, del, format, shutdown, sudo, curl…) rifiutati. Non è un container: il programma resta con i tuoi permessi e può usare la rete. Per codice di cui non ti fidi usa una macchina virtuale.

## Avatar a scelta — fatto
- Impostazioni → Aspetto e personalizzazione → **Avatar**: griglia con MIA, "Rossa", "Cyber" (le due immagini fornite) e le immagini aggiunte dall'utente. Un clic applica subito; "Aggiungi immagine…" importa PNG/JPG/WEBP/BMP (`core/avatars.py`, salvate in `<dati>/avatars`); "Rimuovi" cancella solo quelle aggiunte. La scelta è nel file di configurazione (`avatar`).
- Movimenti: ogni avatar ha occhi e bocca regolati. "Rossa" ha la bocca coperta dalla mano, quindi non muove la bocca (solo ammiccamento e oscillazione). Per un'immagine aggiunta, se i modelli del volto sono installati (quelli del blocco schermo) MIA trova occhi e bocca da sola; altrimenti mostra l'immagine senza muovere bocca e occhi, invece di indovinare male.
