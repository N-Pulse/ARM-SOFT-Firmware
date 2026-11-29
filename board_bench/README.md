# Banc de réception de la carte N-Pulse

Ce firmware autonome teste le flash, la liaison série et un seul moteur sur le canal PWM7 (WRIST_X dans le pilote du dépôt). Le pupitre indique l’état **renvoyé par la carte**. Le mouvement se vérifie visuellement, en boucle ouverte. Le firmware utilise l’horloge interne HSI16, le démarrage et les en-têtes STM32 du dépôt.

## Branchement

| Fonction | Broches du STM32G474QET6 | Branchement ou signal attendu |
| --- | --- | --- |
| Programmation SWD | PA13 SWDIO, PA14 SWCLK, NRST | ST-LINK, référence de tension cible et masse commune |
| Console UART4, 115200 8N1 | PC10 TX, PC11 RX | Adaptateur USB–UART logique 3,3 V. PC10 vers RX, PC11 vers TX, masses reliées |
| Commande PWM7 | PF9 et PF10, TIM15 CH1 et CH2, AF3 | Deux entrées du pont. Brancher le moteur aux **sorties de puissance** du driver |
| Driver externe | PC4 Ext_SLEEP, PD10 Ext_FAULT | Réveil actif haut et défaut actif bas avec pull-up sur le circuit |
| Autres ponts | PG0, PG2, PG4 et PE0, PE1 | Drivers internes en veille et commandes PWM8 à zéro |

Le [fichier CubeMX](../N-PULSE%20FIRMWARE.ioc) donne les broches et les périphériques. Les noms de signaux externes viennent du [schéma de brochage](../board_pinout.jpeg) et le canal WRIST_X du [pilote moteur](../fw/motors/motor_control/drv8848.c). Avant la première mise en puissance, confirmer sur la révision assemblée que PWM7 aboutit au pont piloté par Ext_SLEEP et que PD10 reçoit son signal de défaut. Le firmware garde les deux entrées PWM basses pendant le réveil du driver. [Fiche du DRV8848](https://www.ti.com/lit/ds/symlink/drv8848.pdf)

## Compiler et flasher

Depuis ce dossier dans PowerShell, avec ARM GNU Toolchain dans le PATH, compiler puis prévisualiser la commande si souhaité.

```powershell
.\build.ps1
.\flash.ps1 -SerialNumber VOTRE_SN -DryRun
```

Alimenter la logique, puissance moteur coupée. Brancher le ST-LINK et relever le numéro de la sonde. Le script recompile l’ELF du banc, écrit la flash, vérifie l’écriture puis redémarre la carte. Le flash remplace le programme présent sur la cible.

```powershell
& "C:\Program Files\STMicroelectronics\STM32Cube\STM32CubeProgrammer\bin\STM32_Programmer_CLI.exe" -l stlink
.\flash.ps1 -SerialNumber VOTRE_SN
```

Pour une autre installation de CubeProgrammer, passer le chemin du CLI avec `-ProgrammerPath`.

## Lancer le pupitre

Avec Python 3 et Tkinter, depuis ce même dossier :

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python panel.py
```

1. Choisir le port de l’adaptateur UART4 et cliquer sur **Connecter**. Le message « Firmware du banc identifié » confirme que le STM32 exécute le bon programme et répond sur UART4. Cette étape fonctionne avec la puissance moteur coupée.
2. Pour la première mise sous tension, utiliser une alimentation limitée en courant selon le moteur et le driver. Laisser le moteur à vide. En cas de défaut, corriger sa cause puis appuyer sur **Arrêt** pour revenir au repos.
3. Cliquer sur **Armer** puis **Sens A** ou **Sens B** dans les cinq secondes. TIM15 produit 200 périodes à 1 kHz et 5 % sur une entrée, l’autre reste basse. Une nouvelle impulsion exige un nouvel armement. **Arrêt** coupe le pont. La durée maximale est imposée sur la carte, même si le câble série est retiré.
4. Si le moteur reste immobile, vérifier au scope l’impulsion sur PF9 puis PF10 et le réveil sur PC4. Une impulsion à 5 % peut rester sous le seuil de démarrage mécanique. Le banc ne mesure ni courant ni vitesse.

Un terminal série peut aussi envoyer une commande ASCII par ligne (LF ou CRLF). `HELLO` désarme et renvoie `NPULSE-BENCH/1`. `STATUS`, `ARM`, `FWD`, `REV` et `STOP` renvoient l’état ou `REFUSED`. Le premier essai sans mouvement consiste à envoyer `HELLO`, puis `STATUS`.

Les tests PC du pupitre s’exécutent avec `.\.venv\Scripts\python test_panel.py` et utilisent un port simulé.
