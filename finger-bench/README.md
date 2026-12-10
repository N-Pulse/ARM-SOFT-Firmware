# STM32 single-motor encoder bench

This **NUCLEO-G474RE / STM32G474RET6** bench tests one incremental-encoder motor driven by an L298N bridge. It has no electrical or application connection to the former N-Pulse electronics.

## Commander un doigt

Ouvrez un terminal dans `finger-bench/`. Après avoir compilé et flashé le firmware, utilisez Python 3.10 ou supérieur avec Tkinter pour lancer l’interface. [Guide de compilation et de flash](docs/BENCH_TEST_GUIDE.md)

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r tools/requirements-motor-bench.txt
.\.venv\Scripts\python.exe tools/finger_bench.py
```

1. Sélectionnez le port ST-LINK et cliquez sur **Connecter**.
2. Puissance moteur coupée, cliquez sur **Charger l’encodeur**. Bougez le doigt à la main et vérifiez que le comptage progresse dans le sens voulu. Rouvrez le doigt puis cliquez sur **Définir 0° doigt ouvert**.
3. Renseignez la **course réelle** du montage. Vérifiez le [câblage](docs/BENCH_WIRING.md) et la limite de courant de l’alimentation, cochez la confirmation puis cliquez sur **Armer**.
4. Entrez l’angle de sortie du réducteur et cliquez sur **Aller à l’angle**. Le STM32 accélère puis freine la consigne avant l’arrivée. Réglez la **Vitesse rampe** et l’**Accélération** avant d’armer, avec **18 °/s** et **9 °/s²** au départ. Pour le premier essai, utilisez une petite consigne à vide et vérifiez le sens. Une fois en position, le PID maintient l’angle et le bouton accepte une nouvelle cible. **Arrêter** désarme. La déconnexion, un défaut ou un écart sous charge trop grand pendant une seconde désarment aussi.

Le profil utilise le **FAULHABER IEP3-4096**, soit 4096 périodes par canal et par tour moteur, avec un décodage ×4 et le rapport de réduction du 14GPT marqué 203:1. Le rapport, les gains PI, la tolérance d’arrivée et la temporisation d’écart sont dans [finger_bench.py](tools/finger_bench.py). Le seuil d’écart sous charge, initialement à 3°, et le plafond PWM, initialement à 5 % et réglable jusqu’à 100 %, se règlent dans la fenêtre avant d’armer. Les réglages de départ restent à valider sur le montage. Vérifiez le code de bobinage du moteur avant de choisir la tension. [Fiche de l’encodeur](https://www.faulhaber.com/fileadmin/Import/Media/EN_IEP3-4096_DFF.pdf) · [Série 1218 SXR](https://eshop.faulhaber.com/en/1218-...-SXR/Serie-1218-...-SXR)

Chaque connexion crée un CSV horodaté dans **recordings/**. Il contient la cible finale, la consigne instantanée, l’angle mesuré, l’écart de suivi, le PWM, l’état et les défauts. Relevez le couple avec le dynamomètre.

Le bouton **Courbes** affiche les mesures en direct ou le dernier essai si le banc est déconnecté. **Ouvrir un CSV** permet de revoir un autre essai. Les traits rouges indiquent le premier échantillon de chaque défaut. Les courbes utilisent Matplotlib, disponible avec les dépendances de `tools/requirements-motor-bench.txt`.

## Bench console

```powershell
.\build.ps1 -Rebuild
python tests/bench/run_tests.py
python -m pip install -r tools/requirements-motor-bench.txt
python tools/motor_bench.py --list
python tools/motor_bench.py --port COM6 --plot --csv response.csv --save-plot response.png
```

The image is `build/bench/motor-bench.elf` (also HEX and BIN). Building never flashes anything. Start with motor power disconnected. Calibration and all motion configuration start unset; there is no startup movement.

Read these documents before connecting motor power:

- [Overview and architecture](docs/BENCH_OVERVIEW.md)
- [Verified pin mapping and unresolved electrical specifications](docs/BENCH_WIRING.md)
- [Ordered hardware commissioning guide](docs/BENCH_TEST_GUIDE.md)
- [Exact serial protocol and units](docs/BENCH_PROTOCOL.md)
- [PC monitor, recording and step analysis](docs/BENCH_PC_TOOL.md)
- [Implementation and verification report](docs/BENCH_IMPLEMENTATION_REPORT.md)

The firmware source list is in `tools/firmware.mk`. No current acquisition or software overcurrent protection exists.
