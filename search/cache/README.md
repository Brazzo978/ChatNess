# Cache delle letture web pubbliche

Il lettore web può riutilizzare per un massimo di 15 minuti una risposta HTML
completa, ottenuta con la sua richiesta HTTPS anonima dopo le verifiche di URL e
DNS. L'origine deve autorizzare il riuso condiviso con `Cache-Control: public`
o `s-maxage`. Il TTL è al massimo 5 minuti in assenza di una durata dichiarata
e tiene conto di `Age`, `Date` e, quando applicabile, `Expires`.

La cache esclude URL con query, frammenti, codifiche o percorsi che sembrano
contenere credenziali o identificatori privati. Esclude inoltre risposte con
cookie, restrizioni di caching o varianti diverse dagli header fissi del lettore.
Il valore contiene solo il charset e il corpo HTML fino a 384 KiB. La chiave è
un hash dell'URL, con il prefisso `strata:web:v1:`. Termini di ricerca, risultati
SearXNG, PDF, domande, cronologia e sessioni sono fuori da questo percorso.
`studio_webcache.get(url)` rende `(body, charset)` o `None`.
`studio_webcache.put(url, status_code=..., headers=..., body=..., charset=...,
complete=...)` rende `True` solo se Valkey conferma il salvataggio con scadenza.
Mantenere gli header anonimi originali quando si usa questa API. Aggiornare la
versione della chiave e il prefisso nell'ACL se il profilo della richiesta cambia.

## Configurazione

Servono Valkey in `/usr/bin/valkey-server`, l'utente di sistema dedicato `strata-webcache` e il
gruppo esistente `strata-chat-history`. Installare questa unità dedicata e il
relativo file di configurazione. Il gruppo può accedere al socket e alle
operazioni limitate al prefisso della cache. Il servizio usa solo il socket Unix
e conserva fino a 128 MiB di dati senza scrivere snapshot o AOF.

```sh
getent group strata-chat-history >/dev/null || sudo groupadd --system strata-chat-history
getent passwd strata-webcache >/dev/null || sudo useradd --system --no-create-home --shell /usr/sbin/nologin strata-webcache
sudo install -D -m 0644 search/cache/valkey.conf /etc/strata-webcache/valkey.conf
sudo install -D -m 0644 search/cache/strata-webcache.service /etc/systemd/system/strata-webcache.service
sudo systemctl daemon-reload
sudo systemd-analyze verify /etc/systemd/system/strata-webcache.service
sudo systemctl enable --now strata-webcache.service
```

Per ogni servizio chat da abilitare, impostare
`Environment=STRATA_WEBCACHE_SOCKET=/run/strata-webcache/cache.sock` nel suo
drop-in systemd e verificare che il processo appartenga a `strata-chat-history`.
Il socket deve risultare `strata-webcache:strata-chat-history` con modo `660` e
`PING` deve rispondere `PONG`. Verificare con l'utente del servizio chat e
con il suo gruppo supplementare, per esempio eseguendo
`sudo -u "$chat_user" -g strata-chat-history valkey-cli -s /run/strata-webcache/cache.sock PING`
dopo aver assegnato a `chat_user` l'utente del servizio. Controllare i socket di ascolto con `ss -lx`
e `ss -ltnp`. Con l'ambiente assente, il lettore salta la cache. In caso di errore
o timeout (50 ms per operazione), continua a leggere direttamente l'origine.

Per disattivare la cache, togliere la variabile dai servizi chat interessati,
applicare i drop-in e riavviare quei servizi, quindi arrestare e disabilitare
`strata-webcache.service`. Il contenuto volatile viene scartato allo stop.

Riferimenti di configurazione e interoperabilità.

- [Configurazione Valkey](https://github.com/valkey-io/valkey/blob/unstable/valkey.conf)
- [Regole di accesso Valkey](https://valkey.io/topics/acl/)
- [Politiche di rimozione Valkey](https://valkey.io/topics/lru-cache/)
- [Protocollo RESP](https://valkey.io/topics/protocol/)
- [SET con scadenza](https://valkey.io/commands/set/)
- [Direttive di esecuzione systemd](https://www.freedesktop.org/software/systemd/man/latest/systemd.exec.html)
- [RFC 9111 sul caching HTTP](https://www.rfc-editor.org/rfc/rfc9111.html)
