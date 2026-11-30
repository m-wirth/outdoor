# Trailbox auf Staging deployen

## Ablauf und Pfade

| Schritt | Tool und Pfad |
| --- | --- |
| Auslösen | [GitHub Actions](../.github/workflows/deploy-staging.yml) prüft Pull Requests gegen `staging`. Ein Push auf `staging` startet nach erfolgreichen Tests das Deployment. Ein manueller Start ist für `staging` vorgesehen. |
| Bauen und testen | Node.js 24 und die pnpm-Version aus [package.json](../package.json). `pnpm install --frozen-lockfile`, `pnpm test` und `pnpm build:staging` erzeugen den Angular-Build mit Basispfad `/` in `dist/outdoor/browser/`. |
| Übertragen | GitHub Actions packt den Build als `staging-site.tar.gz` und speichert ihn sieben Tage als Artefakt. Der Deploy-Job lädt das Artefakt desselben Runs und streamt es mit OpenSSH an den Server. |
| Veröffentlichen | [deploy-staging-server.py](../scripts/deploy-staging-server.py) legt unter `<Staging-Verzeichnis>/releases/` ein neues Verzeichnis an, entpackt und prüft den Inhalt und schaltet `<Staging-Verzeichnis>/current` atomar darauf um. |
| Prüfen | `curl` lädt den Release-Marker und die Startseite über HTTPS. GitHub Actions vergleicht die Release-ID und den SHA-256-Hash mit den Werten aus dem Build-Job. |

## Einmaliges Setup

`/srv/www/trailbox-staging` und `trailbox-deploy` sind Beispielwerte.
Vor dem Umschalten den SSH-Zielhost, Port, das Deploy-Konto und den aktuellen Webroot mit der Hosting-Konfiguration abgleichen. Dieser Ablauf setzt OpenSSH, Linux, Python 3 und die Möglichkeit voraus, ein serverseitiges Kommando und den Webroot zu konfigurieren.

1. Ein eigenes SSH-Konto ohne sudo und mit Schreibzugriff auf das dedizierte Staging-Verzeichnis einrichten. Der Webserver braucht Lese- und Traversierrechte. Serverkonfiguration und Deploy-Skript gehören einem Administratorkonto.
2. Als Server-Admin das Skript installieren und die Release-Verzeichnisse anlegen. Den tatsächlichen Pfad in allen folgenden Schritten verwenden.

   ```bash
   sudo install -D -o root -g root -m 0755 scripts/deploy-staging-server.py \
     /usr/local/libexec/trailbox-staging-deploy
   sudo install -d -o trailbox-deploy -m 0755 \
     /srv/www/trailbox-staging /srv/www/trailbox-staging/releases
   ```

3. Den bisherigen bereitgestellten Stand vor der Webroot-Umstellung sichern. Ihn bei einer bestehenden Site als erstes Release übernehmen und `current` darauf zeigen lassen. Den Virtual Host für `trailbox.wirthaus.ch` auf `/srv/www/trailbox-staging/current` stellen. Dateien statisch mit HTTPS ausliefern und serverseitige Ausführung abschalten. Sicherstellen, dass der Webserver dem Symlink folgen darf und den Release-Marker als echte Datei ausliefert. Die HTTPS-Prüfung setzt voraus, dass der Runner Startseite und Marker erreichen kann und der Server die Startseite bytegenau ausliefert.
4. Einen dedizierten ED25519-Schlüssel erzeugen. Den öffentlichen Schlüssel im Deploy-Konto in `~/.ssh/authorized_keys` als *Forced Command* hinterlegen. Der Befehl akzeptiert das Release-Archiv über Standardeingabe. SSH deaktiviert mit `restrict` unter anderem Terminal und Portweiterleitungen.

   ```text
   restrict,command="/usr/bin/timeout 120 /usr/local/libexec/trailbox-staging-deploy /srv/www/trailbox-staging" ssh-ed25519 <öffentlicher Schlüssel>
   ```

5. In GitHub unter **Settings → Environments** das Environment `staging` erstellen. Deployments auf den Branch `staging` beschränken. Den Branch mit PR-Reviews und Statuschecks schützen und Force-Push sperren. Falls der GitHub-Tarif es unterstützt und eine Freigabe gewünscht ist, im Environment zusätzlich Required Reviewers konfigurieren.
6. Die folgenden Werte im Environment hinterlegen. Anschliessend den ersten Push auf `staging` bzw. einen manuellen Run auslösen und die HTTPS-Prüfung im Run kontrollieren. GitHub bietet den manuellen Start an, sobald die Workflow-Datei im Default-Branch liegt.

| GitHub-Eintrag | Art | Wert |
| --- | --- | --- |
| `STAGING_SSH_HOST` | Variable | SSH-Endpunkt des Servers. Dieser kann von der Website-Domain abweichen. |
| `STAGING_SSH_PORT` | Variable | SSH-Port, standardmässig 22 |
| `STAGING_SSH_USER` | Variable | dediziertes Deploy-Konto |
| `STAGING_SSH_KNOWN_HOSTS` | Variable | Host-Key-Zeile für den SSH-Endpunkt, bei anderem Port als `[host]:port`. Fingerprint über Serverkonsole oder Hosting-Panel verifizieren. |
| `STAGING_SSH_PRIVATE_KEY` | Secret | privater Teil des dedizierten Deploy-Schlüssels |

Der GitHub-Runner muss den SSH-Endpunkt und die HTTPS-URL erreichen können. Falls der Server SSH nur aus einem internen Netz akzeptiert, braucht der Deploy-Job einen Runner mit passendem Netzpfad.

## Zugriffe und Schlüssel

- Der Build-Job verwendet das kurzlebige `GITHUB_TOKEN` mit `contents: read` für den Checkout. Der Deploy-Job hat keine GitHub-API-Berechtigungen. PR-Jobs erhalten das SSH-Secret nicht.
- Die Server-Authentifizierung erfolgt mit dem separaten SSH-Schlüssel. Nur der Deploy-Schritt erhält den privaten Schlüssel. Der Server bindet den öffentlichen Schlüssel an das feste Release-Kommando. Der Runner prüft den verifizierten SSH-Hostkey und bricht bei Abweichungen ab.
- Ein **Personal Access Token (PAT)** ist für diesen Ablauf unnötig. Ein PAT authentifiziert GitHub-API- oder Git-Operationen und dient hier nicht als Serverzugang. Falls später ein anderes privates Repository eingebunden wird, eignet sich ein kurzlebiges, auf dieses Repository beschränktes GitHub-App-Installationstoken. Als Alternative kommt ein ablaufender Fine-grained PAT mit den minimal nötigen Repository-Rechten infrage.
- Bei Schlüsselrotation zuerst den neuen öffentlichen Schlüssel hinterlegen, das Environment-Secret aktualisieren und einen erfolgreichen Deploy prüfen. Danach den alten Schlüssel entfernen. Bei Verdacht auf Offenlegung den alten Schlüssel sofort serverseitig widerrufen.
- `public/app-settings.json` ist Teil der statischen Website. Das clientseitige Passwort ist kein serverseitiger Zugriffsschutz. Falls Staging vertraulich sein soll, den Zugriff vor dem Webserver regeln und der HTTPS-Prüfung einen entsprechend beschränkten Zugang geben.

## Fehlerfall und Rollback

Ein fehlgeschlagenes Paket wird vor dem Umschalten verworfen. Ein negativer HTTPS-Test nach dem Umschalten markiert den GitHub-Run als fehlgeschlagen. Die vorherige Version bleibt für einen kontrollierten Rollback auf dem Server verfügbar.

Für den Rollback den gewünschten Release-Ordner anhand der Release-Marker oder der Deploy-Logs ermitteln. Als Staging-Administrator im Beispielpfad die gleiche Sperre wie der Deploy-Handler verwenden und den Symlink atomar umschalten. `release-ABC123` im Beispiel durch den geprüften Ordnernamen ersetzen.

```bash
cd /srv/www/trailbox-staging
flock .deploy.lock sh -eu -c '
  target="releases/$1"
  test -s "$target/index.html"
  temp_dir=$(mktemp -d .rollback.XXXXXXXX)
  trap '\''rm -rf -- "$temp_dir"'\'' EXIT
  ln -s -- "$target" "$temp_dir/current"
  mv -Tf -- "$temp_dir/current" current
' sh release-ABC123
```

Anschliessend Startseite und Release-Marker über HTTPS prüfen. Alte Releases anhand der Staging-Aufbewahrung regelmässig bereinigen. Dabei das Ziel von `current` und mindestens einen bestätigten Rollback-Stand behalten.

## OWASP Top 10 CI/CD Security Risks

| OWASP-Risiko | Relevanz und Massnahmen für Trailbox |
| --- | --- |
| CICD-SEC-1 **Insufficient Flow Control Mechanisms** | Direkte oder erzwungene Pushes können Reviews umgehen. Branch-Regeln, Pflichtchecks und bei Bedarf eine Deployment-Freigabe absichern. |
| CICD-SEC-2 **Inadequate Identity and Access Management** | Zu breite GitHub- oder Serverrollen vergrössern den möglichen Schaden. Workflow-Berechtigungen sind pro Job beschränkt. Ein separates SSH-Konto soll nur Staging verändern können. |
| CICD-SEC-3 **Dependency Chain Abuse** | Schadcode kann durch npm-Pakete oder Actions eingeschleust werden. Der Build verwendet das eingefrorene Lockfile und Action-Commit-SHAs. Abhängigkeiten und Updates weiterhin prüfen. |
| CICD-SEC-4 **Poisoned Pipeline Execution (PPE)** | Manipulierte PRs oder Build-Skripte können im Runner Code ausführen. PRs bauen ohne Deployment-Zugang. Änderungen am Workflow, Lockfile und Deploy-Skript besonders prüfen. |
| CICD-SEC-5 **Insufficient PBAC (Pipeline-Based Access Controls)** | Ein kompromittierter Schritt kann alle Rechte seines Jobs ausnutzen. Build und Deploy verwenden getrennte Runner-Jobs. Auf dem Server beschränkt das Forced Command den Einsatz des Schlüssels auf den Release-Upload. |
| CICD-SEC-6 **Insufficient Credential Hygiene** | SSH-Schlüssel können über Logs, Artefakte oder zu lange Gültigkeit abfliessen. Das Environment-Secret nur im SSH-Schritt verwenden, temporäre Schlüsseldateien entfernen und Schlüssel gezielt rotieren. |
| CICD-SEC-7 **Insecure System Configuration** | Ungeprüfte Hostkeys, öffentliche Verzeichnislisten und ausführbare Uploads erhöhen das Risiko. SSH-Hostkey verifizieren und den Webroot statisch mit TLS ausliefern. |
| CICD-SEC-8 **Ungoverned Usage of 3rd Party Services** | Drittanbieter-Actions laufen im Runner und können dessen Rechte nutzen. Die eingesetzten Actions sind auf feste Commits gepinnt. Weitere Anbieter und Actions vor Aufnahme prüfen. |
| CICD-SEC-9 **Improper Artifact Integrity Validation** | Ein manipuliertes Build-Artefakt könnte ausgeliefert werden. Der Deploy-Job bezieht das Paket aus demselben Run. Die HTTPS-Prüfung vergleicht Release-ID und Startseite. Eine unabhängig verifizierte Signatur oder Attestierung des Gesamtpakets ist nicht eingerichtet. |
| CICD-SEC-10 **Insufficient Logging and Visibility** | Ohne nachvollziehbare Runs bleiben Fehl-Deployments und verdächtige Zugriffe unklar. GitHub protokolliert den Deployment-Run. Der Server-Handler meldet Release-ID und Ordner an den Run. SSH-Logs und Fehlermeldungen in die bestehende Überwachung aufnehmen. |

[OWASP Top 10 CI/CD Security Risks](https://owasp.org/www-project-top-10-ci-cd-security-risks/)
