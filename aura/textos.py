"""Fixed lines Artemis says and the visible texts, as data. `t(key, **kw)` is the line in the language of the
conversation (fallback: that language -> English; "es" is the source). `ui(text)` translates a text of the windows,
keyed by its Spanish source, to the user's main language. In memory only: no disk access per call."""

from __future__ import annotations

import idioma

ORDER = ("es", "en", "pt", "fr", "de", "it")

# key: (es, en, pt, fr, de, it)
_T = {
    "yes": ("¿Sí?", "Yes?", "Sim?", "Oui ?", "Ja?", "Sì?"),
    "mode_manual": ("Modo manual.", "Manual mode.", "Modo manual.", "Mode manuel.", "Manueller Modus.", "Modalità manuale."),
    "mode_normal": ("Modo normal.", "Normal mode.", "Modo normal.", "Mode normal.", "Normaler Modus.", "Modalità normale."),
    "mode_auto": ("Modo automático.", "Automatic mode.", "Modo automático.", "Mode automatique.",
                  "Automatikmodus.", "Modalità automatica."),
    "stop_all": ("Paro todo.", "Stopping everything.", "Vou parar tudo.", "J'arrête tout.", "Ich stoppe alles.",
                 "Fermo tutto."),
    "idle": ("No estoy haciendo nada ahora.", "I'm not doing anything right now.", "Não estou fazendo nada agora.",
             "Je ne fais rien en ce moment.", "Ich mache gerade nichts.", "Al momento non sto facendo nulla."),
    "idle_status": ("Ahora mismo no estoy haciendo nada.", "I'm not doing anything right now.",
                    "Agora mesmo não estou fazendo nada.", "Je ne fais rien pour le moment.",
                    "Ich mache im Moment nichts.", "In questo momento non sto facendo nulla."),
    "cancelled": ("Cancelado: {what}.", "Cancelled: {what}.", "Cancelado: {what}.", "Annulé : {what}.",
                  "Abgebrochen: {what}.", "Annullato: {what}."),
    "paused": ("En pausa.", "Paused.", "Em pausa.", "En pause.", "Pausiert.", "In pausa."),
    "resumed": ("Sigo.", "Carrying on.", "Continuo.", "Je continue.", "Ich mache weiter.", "Continuo."),
    "nothing_paused": ("No tengo nada en pausa.", "I have nothing paused.", "Não tenho nada em pausa.",
                       "Je n'ai rien en pause.", "Ich habe nichts pausiert.", "Non ho nulla in pausa."),
    "that_first": ("Primero eso.", "That first.", "Primeiro isso.", "Ça d'abord.", "Das zuerst.", "Prima quello."),
    "nothing_said": ("Aún no te he dicho nada.", "I haven't told you anything yet.", "Ainda não te disse nada.",
                     "Je ne t'ai encore rien dit.", "Ich habe dir noch nichts gesagt.", "Non ti ho ancora detto nulla."),
    "better_now": ("¿Así está mejor?", "Is this better?", "Assim está melhor?", "C'est mieux comme ça ?",
                   "Ist es so besser?", "Così va meglio?"),
    "cannot_change": ("Eso todavía no lo puedo cambiar; ajusta el volumen del sistema.",
                      "I can't change that yet; adjust the system volume.",
                      "Isso ainda não consigo mudar; ajuste o volume do sistema.",
                      "Je ne peux pas encore changer ça ; réglez le volume du système.",
                      "Das kann ich noch nicht ändern; stell die Systemlautstärke ein.",
                      "Questo non posso ancora cambiarlo; regola il volume di sistema."),
    "nothing_to_undo": ("No tengo nada que deshacer.", "I have nothing to undo.", "Não tenho nada para desfazer.",
                        "Je n'ai rien à annuler.", "Ich habe nichts rückgängig zu machen.",
                        "Non ho nulla da annullare."),
    "what_mean": ("¿A qué te refieres?", "What do you mean?", "A que você se refere?", "Que veux-tu dire ?",
                  "Was meinst du?", "A cosa ti riferisci?"),
    "queue_full": ("Tengo demasiadas cosas en cola; espera a que acabe alguna.",
                   "I have too many things queued; wait for one to finish.",
                   "Tenho coisas demais na fila; espere alguma terminar.",
                   "J'ai trop de choses en attente ; attends que l'une se termine.",
                   "Ich habe zu viel in der Warteschlange; warte, bis etwas fertig ist.",
                   "Ho troppe cose in coda; aspetta che ne finisca una."),
    "after_this": ("Después de esto lo hago.", "I'll do it after this.", "Faço isso depois disto.",
                   "Je le fais juste après.", "Das mache ich danach.", "Lo faccio dopo questo."),
    "taking_long": ("Esto tarda un poco; sigo con ello y te aviso al terminar.",
                    "This is taking a while; I'm still on it and I'll tell you when it's done.",
                    "Isto está demorando um pouco; continuo e te aviso quando terminar.",
                    "C'est un peu long ; je continue et je te préviens à la fin.",
                    "Das dauert etwas; ich bleibe dran und sage dir Bescheid.",
                    "Ci vuole un po'; continuo e ti avviso quando finisco."),
    "do_it": ("{what}: ¿lo hago?", "{what}: shall I do it?", "{what}: posso fazer?", "{what} : je le fais ?",
              "{what}: soll ich?", "{what}: lo faccio?"),
    "changes_something": ("cambia algo", "it changes something", "muda algo", "ça modifie quelque chose",
                          "das ändert etwas", "modifica qualcosa"),
    "no_answer": ("No respondiste, así que no lo hice.", "You didn't answer, so I didn't do it.",
                  "Você não respondeu, então não fiz.", "Tu n'as pas répondu, alors je ne l'ai pas fait.",
                  "Du hast nicht geantwortet, also habe ich es nicht getan.",
                  "Non hai risposto, quindi non l'ho fatto."),
    "notices": ("{n} avisos: {items}", "{n} notices: {items}", "{n} avisos: {items}", "{n} avis : {items}",
                "{n} Meldungen: {items}", "{n} avvisi: {items}"),
    "job_done": ("Terminó el encargo {tag}", "Job {tag} is done", "A tarefa {tag} terminou",
                 "La tâche {tag} est terminée", "Auftrag {tag} ist fertig", "L'incarico {tag} è finito"),
    "job_failed": ("El encargo falló {tag}", "Job {tag} failed", "A tarefa {tag} falhou", "La tâche {tag} a échoué",
                   "Auftrag {tag} ist fehlgeschlagen", "L'incarico {tag} è fallito"),
    "improve_started": ("Empiezo a mejorar mi código: {reason}.", "I'm starting to improve my code: {reason}.",
                        "Começo a melhorar o meu código: {reason}.", "Je commence à améliorer mon code : {reason}.",
                        "Ich fange an, meinen Code zu verbessern: {reason}.",
                        "Inizio a migliorare il mio codice: {reason}."),
    "improve_finished": ("Terminé la mejora de mi código.", "I finished improving my code.",
                         "Terminei a melhoria do meu código.", "J'ai fini d'améliorer mon code.",
                         "Die Verbesserung meines Codes ist fertig.", "Ho finito di migliorare il mio codice."),
    "improve_failed": ("La mejora de mi código falló.", "Improving my code failed.",
                       "A melhoria do meu código falhou.", "L'amélioration de mon code a échoué.",
                       "Die Verbesserung meines Codes ist fehlgeschlagen.", "Il miglioramento del mio codice è fallito."),
    "improve_reverted": ("La mejora no salió bien y la deshice.", "The improvement didn't work, so I undid it.",
                         "A melhoria não deu certo e eu a desfiz.", "L'amélioration n'a pas marché, je l'ai annulée.",
                         "Die Verbesserung hat nicht geklappt, ich habe sie zurückgenommen.",
                         "Il miglioramento non è riuscito e l'ho annullato."),
    "improve_failed_why": ("La mejora m{imp} falló: {why}. Pregúntame y te digo qué alcanzó a hacer.",
                           "Improvement m{imp} failed: {why}. Ask me and I'll tell you how far it got.",
                           "A melhoria m{imp} falhou: {why}. Pergunte e eu te digo até onde chegou.",
                           "L'amélioration m{imp} a échoué : {why}. Demande-moi et je te dirai jusqu'où elle est allée.",
                           "Verbesserung m{imp} ist fehlgeschlagen: {why}. Frag mich, wie weit sie kam.",
                           "Il miglioramento m{imp} è fallito: {why}. Chiedimi e ti dico fin dove è arrivato."),
    "out_of_turns": ("al agente se le acabaron los turnos antes de terminar; no dejó cambios",
                     "the agent ran out of turns before finishing; it left no changes",
                     "o agente ficou sem turnos antes de terminar; não deixou mudanças",
                     "l'agent a épuisé ses tours avant de finir ; il n'a rien changé",
                     "dem Agenten gingen die Schritte aus; er hat nichts geändert",
                     "l'agente ha esaurito i turni prima di finire; non ha lasciato modifiche"),
    "restarted_with": ("Terminé la mejora y ya me reinicié con ella: {what}",
                       "I finished the improvement and restarted with it: {what}",
                       "Terminei a melhoria e já reiniciei com ela: {what}",
                       "J'ai fini l'amélioration et j'ai redémarré avec : {what}",
                       "Die Verbesserung ist fertig und ich habe neu gestartet: {what}",
                       "Ho finito il miglioramento e mi sono riavviata: {what}"),
    "restarted": ("Terminé la mejora y ya me reinicié con ella.", "I finished the improvement and restarted with it.",
                  "Terminei a melhoria e já reiniciei com ela.", "J'ai fini l'amélioration et j'ai redémarré avec.",
                  "Die Verbesserung ist fertig und ich habe damit neu gestartet.",
                  "Ho finito il miglioramento e mi sono riavviata."),
    "status_doing": ("Estoy con {what}", "I'm working on {what}", "Estou com {what}", "Je suis sur {what}",
                     "Ich arbeite an {what}", "Sto lavorando a {what}"),
    "status_and": (" y con ", " and ", " e com ", " et sur ", " und an ", " e a "),
    "status_paused": ("en pausa: {what}", "paused: {what}", "em pausa: {what}", "en pause : {what}",
                      "pausiert: {what}", "in pausa: {what}"),
    "status_next": ("luego tengo {what}", "next I have {what}", "depois tenho {what}", "ensuite j'ai {what}",
                    "danach habe ich {what}", "poi ho {what}"),
    "status_background": ("En segundo plano sigue {what}.", "Still running in the background: {what}.",
                          "Em segundo plano continua {what}.", "En arrière-plan : {what}.",
                          "Im Hintergrund läuft noch {what}.", "In background continua {what}."),
    "back": ("Ya volví.", "I'm back.", "Voltei.", "Me revoilà.", "Ich bin wieder da.", "Sono tornata."),
    "ack_voy": ("Dale, ya voy.", "Okay, on it.", "Certo, já vou.", "D'accord, j'y vais.", "Okay, ich mach's.",
                "Va bene, vado."),
    "ack_listo": ("Listo.", "Done.", "Pronto.", "C'est fait.", "Fertig.", "Fatto."),
    "ack_vale": ("Vale.", "Okay.", "Tá bom.", "D'accord.", "Alles klar.", "D'accordo."),
    "ack_momento": ("Un momento.", "One moment.", "Um momento.", "Un instant.", "Einen Moment.", "Un momento."),
    "heard_unclear": ("te oí, pero no entendí", "I heard you, but didn't understand", "ouvi você, mas não entendi",
                      "je t'ai entendu, mais pas compris", "ich habe dich gehört, aber nicht verstanden",
                      "ti ho sentito, ma non ho capito"),
    "repeat_please": ("repítelo, por favor", "say it again, please", "repita, por favor", "répète, s'il te plaît",
                      "wiederhole es bitte", "ripetilo, per favore"),
    "ear_local": ("Te oigo con el modelo de este equipo, menos preciso: {why}.",
                  "I'm hearing you with this computer's model, less accurate: {why}.",
                  "Estou ouvindo com o modelo deste computador, menos preciso: {why}.",
                  "Je t'écoute avec le modèle de cet ordinateur, moins précis : {why}.",
                  "Ich höre dich mit dem Modell dieses Rechners, weniger genau: {why}.",
                  "Ti ascolto con il modello di questo computer, meno preciso: {why}."),
    "ear_none": ("No puedo entender lo que dices: {why}, y no tengo un modelo local para tu idioma.",
                 "I can't understand what you say: {why}, and I have no local model for your language.",
                 "Não consigo entender o que você diz: {why}, e não tenho modelo local para o seu idioma.",
                 "Je ne peux pas comprendre ce que tu dis : {why}, et je n'ai pas de modèle local pour ta langue.",
                 "Ich kann dich nicht verstehen: {why}, und ich habe kein lokales Modell für deine Sprache.",
                 "Non riesco a capire quello che dici: {why}, e non ho un modello locale per la tua lingua."),
    "cloud_saldo": ("se acabó el saldo de Gemini (se recarga en aistudio.google.com/billing)",
                    "the Gemini credit ran out (top it up at aistudio.google.com/billing)",
                    "o saldo do Gemini acabou (recarregue em aistudio.google.com/billing)",
                    "le crédit Gemini est épuisé (à recharger sur aistudio.google.com/billing)",
                    "das Gemini-Guthaben ist aufgebraucht (aufladen unter aistudio.google.com/billing)",
                    "il credito Gemini è finito (si ricarica su aistudio.google.com/billing)"),
    "cloud_clave": ("Gemini rechazó la clave", "Gemini rejected the key", "o Gemini recusou a chave",
                    "Gemini a refusé la clé", "Gemini hat den Schlüssel abgelehnt", "Gemini ha rifiutato la chiave"),
    "cloud_cuota": ("Gemini tiene la cuota al límite", "the Gemini quota is at its limit",
                    "a cota do Gemini está no limite", "le quota Gemini est atteint", "das Gemini-Kontingent ist erschöpft",
                    "la quota Gemini è al limite"),
    "cloud_red": ("no hay conexión con Gemini", "there is no connection to Gemini", "não há conexão com o Gemini",
                  "pas de connexion à Gemini", "keine Verbindung zu Gemini", "non c'è connessione con Gemini"),
    "voice_saldo": ("se acabó el saldo de Gemini; se recarga en aistudio.google.com/billing",
                    "the Gemini credit ran out; top it up at aistudio.google.com/billing",
                    "o saldo do Gemini acabou; recarregue em aistudio.google.com/billing",
                    "le crédit Gemini est épuisé ; à recharger sur aistudio.google.com/billing",
                    "das Gemini-Guthaben ist aufgebraucht; aufladen unter aistudio.google.com/billing",
                    "il credito Gemini è finito; si ricarica su aistudio.google.com/billing"),
    "voice_clave": ("Gemini rechazó la clave de la voz", "Gemini rejected the voice key", "o Gemini recusou a chave da voz",
                    "Gemini a refusé la clé de la voix", "Gemini hat den Stimmschlüssel abgelehnt",
                    "Gemini ha rifiutato la chiave della voce"),
    "no_voice": ("No tengo voz: {why}. Mientras tanto te respondo por escrito.",
                 "I have no voice: {why}. Meanwhile I'll answer in writing.",
                 "Estou sem voz: {why}. Enquanto isso respondo por escrito.",
                 "Je n'ai pas de voix : {why}. En attendant je te réponds par écrit.",
                 "Ich habe keine Stimme: {why}. Solange antworte ich schriftlich.",
                 "Non ho voce: {why}. Intanto ti rispondo per iscritto."),
    "cannot_speak": ("Ahora no puedo hablar ({why}); te respondo por escrito.",
                     "I can't speak right now ({why}); I'll answer in writing.",
                     "Agora não consigo falar ({why}); respondo por escrito.",
                     "Je ne peux pas parler pour le moment ({why}) ; je réponds par écrit.",
                     "Ich kann gerade nicht sprechen ({why}); ich antworte schriftlich.",
                     "Ora non posso parlare ({why}); ti rispondo per iscritto."),
    "self_doing": ("Sí: ahora mismo estoy en ello ({tag}).", "Yes: I'm on it right now ({tag}).",
                   "Sim: estou fazendo isso agora ({tag}).", "Oui : je suis dessus ({tag}).",
                   "Ja: ich bin gerade dran ({tag}).", "Sì: ci sto lavorando ({tag})."),
    "self_done": ("Sí: acabo de hacerlo ({tag}).", "Yes: I just did it ({tag}).", "Sim: acabei de fazer ({tag}).",
                  "Oui : je viens de le faire ({tag}).", "Ja: ich habe es gerade getan ({tag}).",
                  "Sì: l'ho appena fatto ({tag})."),
    "self_auto": ("Sí: en modo auto lo hago yo cuando llevas un rato sin hablarme.",
                  "Yes: in auto mode I do it myself when you haven't talked to me for a while.",
                  "Sim: no modo auto faço isso quando você passa um tempo sem falar comigo.",
                  "Oui : en mode auto je le fais quand tu ne me parles pas depuis un moment.",
                  "Ja: im Automatikmodus mache ich das, wenn du eine Weile nicht mit mir sprichst.",
                  "Sì: in modalità auto lo faccio quando non mi parli da un po'."),
    "self_manual": ("No por mi cuenta: en modo manual solo si me lo pides.",
                    "Not on my own: in manual mode only if you ask me.",
                    "Não por conta própria: no modo manual só se você pedir.",
                    "Pas de moi-même : en mode manuel seulement si tu me le demandes.",
                    "Nicht von selbst: im manuellen Modus nur, wenn du mich bittest.",
                    "Non da sola: in modalità manuale solo se me lo chiedi."),
    "self_ask": ("En este modo te pregunto antes. En modo auto lo hago cuando llevas un rato sin hablarme.",
                 "In this mode I ask you first. In auto mode I do it when you haven't talked to me for a while.",
                 "Neste modo pergunto antes. No modo auto faço quando você passa um tempo sem falar comigo.",
                 "Dans ce mode je te demande d'abord. En mode auto je le fais quand tu ne me parles pas depuis un moment.",
                 "In diesem Modus frage ich zuerst. Im Automatikmodus mache ich es, wenn du eine Weile still bist.",
                 "In questa modalità ti chiedo prima. In modalità auto lo faccio quando non mi parli da un po'."),
    # background routines ({name}: what he called it, {id}: its id)
    "rt_no_start": ("La rutina «{name}» ({id}) no pudo empezar: {why}.", "Routine “{name}” ({id}) could not start: {why}.",
                    "A rotina «{name}» ({id}) não pôde começar: {why}.", "La routine « {name} » ({id}) n'a pas pu démarrer : {why}.",
                    "Routine „{name}“ ({id}) konnte nicht starten: {why}.", "La routine «{name}» ({id}) non è partita: {why}."),
    "rt_cancelled": ("Cancelé la rutina «{name}» ({id}) tras {time}.", "I cancelled routine “{name}” ({id}) after {time}.",
                     "Cancelei a rotina «{name}» ({id}) após {time}.", "J'ai annulé la routine « {name} » ({id}) après {time}.",
                     "Ich habe die Routine „{name}“ ({id}) nach {time} abgebrochen.", "Ho annullato la routine «{name}» ({id}) dopo {time}."),
    "rt_hung": ("Paré la rutina «{name}» ({id}): {time} y sin actividad (colgada).",
                "I stopped routine “{name}” ({id}): {time} with no activity (hung).",
                "Parei a rotina «{name}» ({id}): {time} sem atividade (travada).",
                "J'ai arrêté la routine « {name} » ({id}) : {time} sans activité (bloquée).",
                "Ich habe die Routine „{name}“ ({id}) gestoppt: {time} ohne Aktivität (hängt).",
                "Ho fermato la routine «{name}» ({id}): {time} senza attività (bloccata)."),
    "rt_timeout": ("La rutina «{name}» ({id}) superó su tiempo máximo ({time}) y la paré.",
                   "Routine “{name}” ({id}) exceeded its time limit ({time}) and I stopped it.",
                   "A rotina «{name}» ({id}) passou do tempo máximo ({time}) e eu a parei.",
                   "La routine « {name} » ({id}) a dépassé sa durée maximale ({time}) et je l'ai arrêtée.",
                   "Routine „{name}“ ({id}) hat ihr Zeitlimit ({time}) überschritten; ich habe sie gestoppt.",
                   "La routine «{name}» ({id}) ha superato il tempo massimo ({time}) e l'ho fermata."),
    "rt_timeout_away": ("La rutina «{name}» ({id}) superó su tiempo máximo ({time}) y se paró.",
                        "Routine “{name}” ({id}) exceeded its time limit ({time}) and was stopped.",
                        "A rotina «{name}» ({id}) passou do tempo máximo ({time}) e parou.",
                        "La routine « {name} » ({id}) a dépassé sa durée maximale ({time}) et s'est arrêtée.",
                        "Routine „{name}“ ({id}) hat ihr Zeitlimit ({time}) überschritten und wurde gestoppt.",
                        "La routine «{name}» ({id}) ha superato il tempo massimo ({time}) e si è fermata."),
    "rt_download_ok": ("La descarga «{name}» ({id}) terminó: {what}.", "Download “{name}” ({id}) finished: {what}.",
                       "O download «{name}» ({id}) terminou: {what}.", "Le téléchargement « {name} » ({id}) est terminé : {what}.",
                       "Download „{name}“ ({id}) ist fertig: {what}.", "Il download «{name}» ({id}) è finito: {what}."),
    "rt_install_ok": ("La instalación de «{name}» ({id}) terminó bien", "Installing “{name}” ({id}) finished fine",
                      "A instalação de «{name}» ({id}) terminou bem", "L'installation de « {name} » ({id}) a réussi",
                      "Die Installation von „{name}“ ({id}) war erfolgreich", "L'installazione di «{name}» ({id}) è riuscita"),
    "rt_ok": ("La rutina «{name}» ({id}) terminó bien en {time}.", "Routine “{name}” ({id}) finished fine in {time}.",
              "A rotina «{name}» ({id}) terminou bem em {time}.", "La routine « {name} » ({id}) a réussi en {time}.",
              "Routine „{name}“ ({id}) war nach {time} erfolgreich.", "La routine «{name}» ({id}) è riuscita in {time}."),
    "rt_orphan": ("La rutina «{name}» ({id}) terminó mientras yo estaba cerrada; no sé su código.",
                  "Routine “{name}” ({id}) ended while I was closed; I don't know its exit code.",
                  "A rotina «{name}» ({id}) terminou enquanto eu estava fechada; não sei o código.",
                  "La routine « {name} » ({id}) s'est terminée pendant que j'étais fermée ; je ne connais pas son code.",
                  "Routine „{name}“ ({id}) endete, während ich geschlossen war; den Code kenne ich nicht.",
                  "La routine «{name}» ({id}) è finita mentre ero chiusa; non conosco il codice."),
    "rt_no_code": ("La rutina «{name}» ({id}) terminó sin código de salida (¿la mataron?).",
                   "Routine “{name}” ({id}) ended with no exit code (was it killed?).",
                   "A rotina «{name}» ({id}) terminou sem código de saída (foi encerrada?).",
                   "La routine « {name} » ({id}) s'est terminée sans code de sortie (tuée ?).",
                   "Routine „{name}“ ({id}) endete ohne Exit-Code (abgeschossen?).",
                   "La routine «{name}» ({id}) è finita senza codice di uscita (è stata terminata?)."),
    "rt_failed": ("La rutina «{name}» ({id}) falló (código {rc}) tras {time}", "Routine “{name}” ({id}) failed (code {rc}) after {time}",
                  "A rotina «{name}» ({id}) falhou (código {rc}) após {time}", "La routine « {name} » ({id}) a échoué (code {rc}) après {time}",
                  "Routine „{name}“ ({id}) ist nach {time} fehlgeschlagen (Code {rc})", "La routine «{name}» ({id}) è fallita (codice {rc}) dopo {time}"),
    "rt_download_failed": ("La descarga «{name}» ({id}) falló: {why}", "Download “{name}” ({id}) failed: {why}",
                           "O download «{name}» ({id}) falhou: {why}", "Le téléchargement « {name} » ({id}) a échoué : {why}",
                           "Download „{name}“ ({id}) ist fehlgeschlagen: {why}", "Il download «{name}» ({id}) è fallito: {why}"),
    "rt_last_line": (" Última línea: {line}", " Last line: {line}", " Última linha: {line}", " Dernière ligne : {line}",
                     " Letzte Zeile: {line}", " Ultima riga: {line}"),
}

_EN_UI = {
    "COMPORTAMIENTO": "BEHAVIOUR", "BÓVEDA": "VAULT", "CONECTORES": "CONNECTORS", "SEGURIDAD": "SECURITY",
    "MODELO": "MODEL", "TEXTO QUE PASA": "PASSING TEXT", "MOTOR (piensa y actúa)": "ENGINE (thinks and acts)",
    "VOZ (escucha y habla)": "VOICE (listens and speaks)", "IDIOMA": "LANGUAGE",
    "Idiomas que hablas": "Languages you speak",
    "Códigos separados por comas (es, en, fr). El primero es el de la interfaz. Vacío = el del sistema. "
    "El oído cambia al reiniciar Artemis.":
        "Codes separated by commas (es, en, fr). The first one is the interface's. Empty = the system's. "
        "Hearing changes when Artemis restarts.",
    "Mostrar la gota": "Show the drop", "Mostrar la gota también cuando está libre": "Show the drop when idle too",
    "Si está apagado, solo aparece mientras trabaja.": "When off, it only appears while working.",
    "Pararla con la tecla Escape": "Stop her with the Escape key",
    "Escape dos veces seguidas detiene todo lo que esté haciendo, estés en la ventana que estés. En una terminal, tres veces.":
        "Pressing Escape twice stops everything she is doing, whatever window you are in. In a terminal, three times.",
    "Leer las respuestas en voz alta": "Read answers aloud", "Micrófono abierto": "Open microphone",
    "Escucha siempre, sin pulsar nada": "Always listening, no button needed",
    "Escribir en vivo lo que digo": "Write what I say as I say it",
    "Bajar mi voz cuando hablas": "Lower my voice when you talk",
    "Si hablas (o suena otra voz) mientras te respondo, bajo el volumen; apagado, sigo igual.": "If you talk (or another voice sounds) while I answer, I turn my volume down; off, I keep going as I am.",
    "Con el reconocimiento de Google Chrome, gratis: tu voz va a Google mientras hablas con ella, y los primeros "
    "3 s de lo demás, para saber si la llamas. Apagado, se transcribe aquí y sale más tarde.":
        "With Google Chrome's recognition, free: your voice goes to Google while you talk with her, and the first "
        "3 s of anything else, to know whether you call her. Off, it is transcribed here and appears later.",
    "Solo si empiezo con «Artemis»": "Only if I start with “Artemis”",
    "Opcional, si el ruido o tus conversaciones lanzan tareas.": "Optional, if noise or chatter starts tasks.",
    "Tus cuentas y tarjetas": "Your accounts and cards",
    "Cifradas en el llavero de tu sistema. Artemis las usa sin ver los valores; las tarjetas, siempre con tu permiso.":
        "Encrypted in your system keyring. Artemis uses them without seeing the values; cards, always with your permission.",
    "Abrir bóveda": "Open vault", "Abrir Artemis al iniciar sesión": "Open Artemis when you sign in", "Tus servicios en línea": "Your online services",
    "Gmail, Calendar, Drive, GitHub, Notion y más, sin abrir el navegador.":
        "Gmail, Calendar, Drive, GitHub, Notion and more, without opening the browser.",
    "Abrir conectores": "Open connectors", "Modo": "Mode",
    "Manual: pregunta antes de cada cambio. Normal: solo lo sensible (enviar, borrar, pagar, terminal, instalar, "
    "ajustes, modificarse). Automático: solo dinero, contraseñas/cuentas y borrados definitivos.":
        "Manual: asks before every change. Normal: only sensitive things (send, delete, pay, terminal, install, "
        "settings, self-change). Automatic: only money, passwords/accounts and permanent deletion.",
    "Tiempo para aprobar, en segundos (sin respuesta = no)": "Time to approve, in seconds (no answer = no)",
    "Seguir hablando sin decir «Artemis» (tras su respuesta), en segundos":
        "Keep talking without saying “Artemis” (after her answer), seconds",
    "Si ella te preguntó algo, esperar tu respuesta, en segundos": "If she asked something, wait for you, seconds",
    "Después de ese tiempo, entender si sigues hablando con ella, en segundos":
        "After that, work out whether you are still talking to her, seconds",
    "Una frase sin «Artemis» solo cuenta si continúa lo que estaban haciendo. La charla, la tele y los vídeos no. "
    "0 = apagado.": "A sentence without “Artemis” only counts if it continues what you were doing. Not chatter, TV or "
                    "videos. 0 = off.",
    "Revisar en la nube las frases cortas (palabras)": "Double-check short sentences in the cloud (words)",
    "El transcriptor local a veces oye «Artemis» como «o» u «hola». Las frases de hasta estas palabras se confirman con "
    "el bueno (en la nube) para no perderte. 0 = nunca.":
        "The local transcriber sometimes mishears “Artemis”. Sentences up to this many words are confirmed by the "
        "better one (cloud) so nothing is lost. 0 = never.",
    "Sesión: si le hablaste hace menos de estos segundos, lo que digas sin «Artemis» no se descarta a ciegas":
        "Session: if you spoke to her less than these seconds ago, words without “Artemis” are not dropped blindly",
    "El modelo decide si era para ella (la charla de la casa sigue en silencio). 0 = apagado.":
        "The model decides whether it was for her (household chatter stays silent). 0 = off.",
    "Mejoras de su código por su cuenta: solo tras estos minutos sin hablarle":
        "Self-improvement: only after these minutes without talking to her",
    "Así nunca empieza una mientras hablas con ella o grabas. 0 = cuando quiera.":
        "So it never starts while you talk to her or record. 0 = whenever.",
    "Si un comando tarda, avisarlo en voz a los (segundos)": "If a command is slow, say so after (seconds)",
    "Una sola vez por tarea; en pantalla ves el tiempo y su última línea. 0 = nunca.":
        "Once per task; the screen shows the time and its last line. 0 = never.",
    "Solo despierta con su nombre": "Only wake up with her name",
    "Sin «Artemis» solo te escucha mientras trabaja o en los segundos de seguimiento tras responderte. Apagado: también "
    "toma órdenes sueltas sin su nombre.": "Without “Artemis” she only listens while working or in the follow-up seconds "
                                          "after answering. Off: she also takes loose orders without her name.",
    "Pasos seguidos por tarea": "Steps in a row per task",
    "Cuántos pasos encadena sola antes de parar y decirte qué falta.":
        "How many steps she chains before stopping and telling you what is left.",
    "Capturas de pantalla por tarea": "Screenshots per task", "Capturas de pantalla por día": "Screenshots per day",
    "Cuántas veces puede mirar la pantalla en una tarea. Cada captura es de pago. 0 = sin límite.":
        "How many times she may look at the screen in a task. Each screenshot costs money. 0 = no limit.",
    "Tope diario entre todas las tareas. 0 = sin límite.": "Daily cap across all tasks. 0 = no limit.",
    "Aprobaciones guardadas («Siempre»)": "Saved approvals (“Always”)", "Permitir el modo Control": "Allow Control mode",
    "Usa tu ratón y teclado reales. Esc dos veces lo detiene; mover el ratón lo pausa.":
        "Uses your real mouse and keyboard. Esc twice stops it; moving the mouse pauses it.",
    "Detener: Esc dos veces, siempre activo.": "Stop: Esc twice, always on.",
    "Cambiar modelo o clave (.env)": "Change model or key (.env)",
    "Tras cambiar .env, sal de Artemis y ábrela de nuevo.": "After changing .env, quit Artemis and open it again.",
    "Ninguna: pregunta según el modo.": "None: she asks according to the mode.", "Quitar": "Remove",
    "Mostrar mis respuestas pasando bajo la onda": "Show my answers passing under the wave",
    "En lugar del cuadro junto al puntero.": "Instead of the box next to the pointer.",
    "Cuando no tengo voz": "When I have no voice", "Siempre": "Always", "Nunca": "Never",
    "Velocidad del texto (píxeles por segundo)": "Text speed (pixels per second)", "Tamaño de la letra": "Font size",
    "Esperándote": "Waiting for you",
    "Modelo": "Model", "El oído: Canary en este equipo, y la nube solo para lo que le dices a Artemis.":
        "Hearing: Canary on this computer, and the cloud only for what you say to Artemis.",
    "Para detenerla: di «Artemis, para» o pulsa el botón de parar de su menú.":
        "To stop her: say \"Artemis, stop\" or press the stop button in her menu.",
    "Proveedor": "Provider", "Voz de las respuestas": "Voice of the answers", "Timbre": "Timbre",
    "Si se acaba el cupo de la voz, volver a probar cada (minutos)": "If the voice quota runs out, retry every (minutes)",
    "Una frase de prueba: con facturación o una clave nueva recupera la voz sola. 0 = esperar a medianoche de Google.":
        "One test sentence: with billing or a new key the voice comes back by itself. 0 = wait for Google's midnight.",
    "Escucharme en tiempo real": "Hear myself live",
    "Ajustes": "Settings",
    "Pídele algo a Artemis": "Ask Artemis for something",
    "Copiar": "Copy",
    "Conectando": "Connecting",
    "Listo": "Ready",
    "Habla cuando quieras, sin tocar nada": "Speak whenever you like, hands free",
    "Prueba de micrófono: Artemis no responde mientras tanto. Usa audífonos.": "Microphone test: Artemis does not answer meanwhile. Use headphones.",
    "Respuesta": "Answer",
    "Ahora": "Now",
    "Detener": "Stop",
    "Conversación": "Conversation",
    "Intensidad del supresor": "Suppressor strength",
    "Puerta: umbral (más alto = solo voz cercana)": "Gate: threshold (higher = close voice only)",
    "Puerta: cuánto baja lo demás": "Gate: how much the rest is lowered",
    "Puerta: apertura": "Gate: attack",
    "Puerta: mantener abierta tras hablar": "Gate: hold after speech",
    "Puerta: cierre": "Gate: release",
    "Volumen del micrófono": "Microphone volume", "◀ Anterior": "◀ Previous",
    "▶ Repetir mi última frase": "▶ Repeat my last sentence",
}
# the Qt windows' own texts (ui_qt/: Ajustes, the menu, the Drop, the vault), English beside their Spanish source
_EN_UI.update({
    "Arranca sola cuando entras en tu cuenta.": "Starts by itself when you sign in.",
    "Cuenta desde que empiezas a hablar; cada respuesta suya lo vuelve a abrir. El anillo verde del puntero muestra "
    "cuánto queda.": "Counts from when you start speaking; each answer of hers opens it again. The green ring around "
                     "the pointer shows how much is left.",
    "El transcriptor local a veces oye «Artemis» como «o» u «hola». Sin conversación abierta, las frases de hasta estas "
    "palabras se confirman con el de la nube para no perderte. 0 = nunca.":
        "The local transcriber sometimes hears \"Aura\" as \"o\" or \"hola\". With no conversation open, sentences of up "
        "to this many words are checked with the cloud one so you are not missed. 0 = never.",
    "Solo con «Solo despierta con su nombre» apagado. El modelo decide si era para ella. 0 = apagado.":
        "Only with \"Only wakes up with her name\" off. The model decides whether it was for her. 0 = off.",
    "Pasos seguidos en una tarea que actúa": "Steps in a row in a task that acts",
    "Luego para y te dice qué falta.": "Then she stops and tells you what is left.",
    "gemini, openai o local (la del sistema, gratis)": "gemini, openai or local (the system's, free)",
    "Manual": "Manual", "Normal": "Normal", "Automático": "Automatic",
    "MICRÓFONO (lo que oye Artemis)": "MICROPHONE (what Artemis hears)", "Cancelación de eco": "Echo cancellation",
    "Quita su propia voz de lo que oye. Apágala solo para probar.":
        "Removes her own voice from what she hears. Turn it off only to test.",
    "Procesado como en Linux (WebRTC)": "Processing as on Linux (WebRTC)",
    "Cancelación de eco, supresor y ganancia de WebRTC, el mismo motor que en Linux, seguidos de DeepFilterNet y la "
    "puerta. Apagado: el procesador de voz de Windows. Cierra y abre Ajustes para ver sus textos.":
        "WebRTC's echo cancellation, suppressor and gain, the same engine as on Linux, followed by DeepFilterNet and "
        "the gate. Off: the Windows voice processor. Close and open Settings to see its texts.",
    "Quitar también la música y los vídeos del PC": "Also remove the PC's music and videos",
    "En Windows ya es así: el cancelador quita todo lo que suena por los altavoces.":
        "On Windows it already works this way: the canceller removes everything the speakers play.",
    "Todo lo que suena en el PC pasa por el cancelador de eco: Artemis no confunde la letra de una canción o un vídeo "
    "con tu voz. Apagado, solo quita su propia voz: con música siempre sonando el cancelador también te apagaría a ti.":
        "Everything the PC plays goes through the echo canceller: Artemis does not mistake the lyrics of a song or a "
        "video for your voice. Off, it only removes her own voice: with music always playing the canceller would "
        "mute you too.",
    "Supresor de ruido": "Noise suppressor",
    "El del procesador de voz de Windows. El neuronal (DeepFilterNet) se enciende con «Intensidad del supresor»: de "
    "serie a 0, porque aquí hacía que te entendiera peor.":
        "The one in the Windows voice processor. The neural one (DeepFilterNet) is turned on with \"Suppressor "
        "strength\": 0 by default, because here it made her understand you worse.",
    "Supresor neuronal (DeepFilterNet) más el de WebRTC: ventilador, calle, teclado, eco del cuarto.":
        "Neural suppressor (DeepFilterNet) plus WebRTC's: fan, street, keyboard, room echo.",
    "Puerta de ruido": "Noise gate",
    "Corta todo lo que llega más bajo que el umbral: la tele, gente lejos. Solo pasa la voz cerca del micrófono. "
    "Súbele el umbral si aún entra la tele; bájalo si te corta a ti.":
        "Cuts everything quieter than the threshold: the TV, people far away. Only a voice close to the microphone "
        "gets through. Raise the threshold if the TV still comes in; lower it if it cuts you.",
    "Supresor de ruido fuerte": "Strong noise suppressor",
    "No existe en Windows: su procesador de voz tiene un solo nivel.":
        "Not on Windows: its voice processor has a single level.",
    "En Windows WebRTC tiene un solo nivel: lo fuerte lo pone DeepFilterNet («Intensidad del supresor»).":
        "On Windows WebRTC has a single level: the strong part comes from DeepFilterNet (\"Suppressor strength\").",
    "Más agresivo con ruidos de fondo continuos.": "More aggressive with steady background noise.",
    "Mejora de voz": "Voice enhancement",
    "Corte de graves (zumbido, golpes). Sin ganancia automática: subía también el eco de su voz.":
        "Low cut (hum, knocks). No automatic gain: it also raised the echo of her voice.",
    "Ganancia automática y corte de graves: tu voz llega clara aunque hables bajo o lejos.":
        "Automatic gain and low cut: your voice arrives clear even if you speak softly or far away.",
    "Oír este PC a distancia": "Hear this PC remotely",
    "Con Chrome Remote Desktop, lo que suena aquí (su voz, los vídeos) se oye donde estés.":
        "With Chrome Remote Desktop, what plays here (her voice, videos) is heard wherever you are.",
    "Hablarle a distancia": "Talk to her remotely",
    "Con Chrome Remote Desktop, Artemis escucha el micrófono del computador desde el que te conectas.":
        "With Chrome Remote Desktop, Artemis listens to the microphone of the computer you connect from.",
    "El volumen del micrófono es el de Windows (hasta 100 %; más arriba lo sube Artemis). El volumen, el supresor y la "
    "puerta se ajustan aquí, al momento.":
        "The microphone volume is Windows' own (up to 100 %; above that Artemis raises it). Volume, suppressor and gate "
        "are adjusted here, instantly.",
    "Oyes tu voz tal como le llega, ya limpia. Mientras está activo, Artemis no te transcribe ni responde. Con altavoces "
    "puede acoplarse: usa audífonos.":
        "You hear your voice as it reaches her, already cleaned. While it is on, Artemis does not transcribe or answer "
        "you. With speakers it can feed back: use headphones.",
    "LO QUE OÍ": "WHAT I HEARD", "Actualizar": "Refresh", "Aún no hay nada grabado.": "Nothing recorded yet.",
    "Todo lo que el micrófono le pasó, también lo que descartó (eco de su voz, voces lejanas, ruido) y por qué. Se "
    "guardan los últimos 200.": "Everything the microphone passed to her, also what she discarded (echo of her "
                                "voice, distant voices, noise) and why. The last 200 are kept.",
    "Así pasan mis respuestas por escrito, de derecha a izquierda.":
        "This is how my written answers pass, from right to left.",
    # the menu and the Drop
    "Salir": "Quit", "Te escucho siempre (o pulsa aquí para hablar ya)": "I always listen (or click here to talk now)",
    "Hablar ya": "Talk now", "Ajustar el micrófono": "Adjust the microphone", "Descartar": "Dismiss",
    "Qué pasó": "What happened", "Tú": "You", "Omitido": "Skipped", "Supresor": "Suppressor", "Puerta": "Gate",
    "Cancelar eco": "Cancel echo", "Escuchando": "Listening", "Pensando": "Thinking", "Trabajando": "Working",
    "En pausa": "Paused", "Hecho": "Done",
    # the vault (Ajustes → BÓVEDA)
    "Añadir cuenta": "Add account", "Añadir tarjeta": "Add card", "Guardar": "Save", "Cargando…": "Loading…",
    "Cambiar": "Change", "Cancelar": "Cancel", "Mostrar": "Show", "Todavía no hay nada guardado.": "Nothing saved yet.",
    "Artemis solo escribirá esta cuenta en esos sitios (con https), en ninguno más.":
        "Artemis will only type this account on those sites (with https), nowhere else.",
    "Preguntarme siempre antes de usarla (banco, pagos…)": "Always ask me before using it (bank, payments…)",
    "Artemis siempre te pedirá permiso antes de escribirla, diciéndote en qué sitio.":
        "Artemis will always ask your permission before typing it, telling you on which site.",
})


def t(key: str, lang: str | None = None, **kw) -> str:
    row = _T[key]
    lang = lang or idioma.current()
    s = row[ORDER.index(lang)] if lang in ORDER[:len(row)] else row[1]
    return s.format(**kw) if kw else s


def ui(text: str) -> str:
    """A text of the windows in the user's main language (Spanish source; not catalogued: as it is)."""
    return text if idioma.main_language() == "es" else _EN_UI.get(text, text)
