<img src="https://raw.githubusercontent.com/Kai71191/Wasserzaehler-ESP-Cam/main/custom_components/wasserzaehler_esp_cam/brand/icon%402x.png" width="128" alt="Icon">

# Wasserzähler ESP Cam

Home-Assistant-Integration, die den Wasserzähler **Kamstrup MULTICAL 21** über ein Kamerabild abliest. Die ESP-Kamera macht nur das Foto, die Auswertung läuft lokal in Home Assistant, ohne Cloud und ohne KI-Modell.

## Installation über HACS (Marketplace)

1. HACS öffnen, oben rechts auf die drei Punkte, dann **Benutzerdefinierte Repositories**
2. `https://github.com/Kai71191/Wasserzaehler-ESP-Cam` eintragen, Typ **Integration**
3. „Wasserzähler ESP Cam“ herunterladen und Home Assistant neu starten
4. **Einstellungen → Geräte & Dienste → Integration hinzufügen → Wasserzähler ESP Cam**
5. Kamera wählen und den aktuellen Zählerstand so eingeben, wie er in der Anzeige steht. Damit findet die Integration die Ziffern im Bild.

## Kamera

Es funktioniert jede Kamera-Entität, zum Beispiel:

- **AI-on-the-edge:** Integration „Generische Kamera“ mit der Bild-URL `http://<IP-Adresse>/capture_with_flashlight`
- **ESPHome:** Vorlage in [`esphome/wasserzaehler-kamera.yaml`](esphome/wasserzaehler-kamera.yaml)

Tipp: Die Kamera nicht aufs Dashboard legen, sonst geht der Blitz ständig an. Das **Kontrollbild** der Integration löst kein Foto aus.

## Entitäten

| Entität | Bedeutung |
|---|---|
| Zählerstand | geprüfter Stand in m³, passend für das Energie-Dashboard |
| Durchfluss | Liter pro Minute |
| Problem | an, wenn viele Bilder in Folge verworfen wurden |
| Kontrollbild | letztes Foto mit eingezeichneter Erkennung |
| Status, Zuletzt gelesen, Erkennungsgüte, Verworfene Bilder in Folge | Diagnose |
| Jetzt lesen, Neu ausrichten, Gelesenen Stand übernehmen | Tasten |

Mit der Aktion `wasserzaehler_esp_cam.stand_setzen` lässt sich der Stand von Hand setzen, zum Beispiel nach einem Zählertausch.

## Absicherungen (in den Optionen einstellbar)

- Der Stand kann nie niedriger werden.
- Schnellere Anstiege als der höchste erlaubte Durchfluss werden verworfen.
- Größere Sprünge gelten erst, wenn ein zweites Bild sie bestätigt.
- Unsicher erkannte Bilder werden übersprungen.

| Option | Vorgabe |
|---|---|
| Abstand zwischen zwei Bildern | 15 s |
| Höchster erlaubter Durchfluss | 40 l/min |
| Zweites Bild nötig ab Sprung von | 5 l |
| Mindestgüte der Erkennung | 30 % |
| Problem melden nach verworfenen Bildern | 20 |
| Durchfluss berechnen über | 60 s |

## Hinweise

- Frühe Version: getestet mit vier echten Fotos und vielen künstlich veränderten Bildern.
- Passt nur zur Anzeige des MULTICAL 21 (5 große und 3 kleine Ziffern).
- Ist die Kamera verrutscht, einmal **Neu ausrichten** drücken.
