# Banc PALM / LITTLE

Le banc commande deux moteurs **MOONS’ DCU10025P12-S104&RS10-12&PG10C-0064** avec une **NUCLEO-G474RE** et un **L298N**. **LITTLE** utilise `OUT1` / `OUT2` et **PALM** utilise `OUT3` / `OUT4`. Le sélecteur **PALM / LITTLE** désarme le moteur précédent. Chaque doigt dispose de son zéro, de sa course et de ses réglages. [Brochage et mise en service](WIRING.md)

## Alimentation

Régler l’alimentation de laboratoire à **13 V** et la raccorder à l’entrée moteur `VS` du L298N, avec limitation de courant. Alimenter la logique du L298N et les encodeurs en **5 V régulé**, avec une masse commune.

## Installation sur Windows

Dans `palm-little-bench/`, avec Python 3.10+ et Tkinter, les outils ARM GNU dans le `PATH` et STM32CubeProgrammer installé. `python -m tkinter` permet de vérifier que l’interpréteur ouvre une fenêtre avant de créer l’environnement.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\build.ps1
```

Couper la puissance moteur et brancher l’USB ST-LINK. Lister les programmateurs puis flasher la carte du banc avec son numéro ST-LINK.

```powershell
& 'C:\Program Files\STMicroelectronics\STM32Cube\STM32CubeProgrammer\bin\STM32_Programmer_CLI.exe' -l stlink
.\flash.ps1 -SerialNumber VOTRE_NUMERO_STLINK
.\.venv\Scripts\python.exe palm_little_bench.py
```

`flash.ps1 -DryRun` affiche les arguments. Sous macOS ou Linux, lancer `python3 tools/build.py`, programmer `build/palm-little-bench.elf` avec `STM32_Programmer_CLI -c port=SWD sn=VOTRE_NUMERO_STLINK -w build/palm-little-bench.elf -v -rst`, puis ouvrir `palm_little_bench.py` avec l’interpréteur où les dépendances sont installées. L’option `--list` affiche les ports série et `--port COM8` présélectionne un port.

Si le ST-LINK apparaît dans la liste et que la connexion échoue avec `Unable to get core ID`, essayez `./flash.ps1 -SerialNumber VOTRE_NUMERO_STLINK -SlowSwd` avec la puissance moteur coupée. Cette option connecte le STM32 en `HOTPLUG` à 50 kHz, puis programme, vérifie et redémarre la carte. [Modes de connexion STM32CubeProgrammer](https://dev.st.com/stm32cube-docs/prog/2.23.0/en/docs/markup/CubeProg_Command_Lines.html#connect)

Si la connexion en `HOTPLUG` réussit mais que l’effacement échoue, essayez `./flash.ps1 -SerialNumber VOTRE_NUMERO_STLINK -UnderReset` avec la puissance moteur coupée. Le ST-LINK utilise la ligne de reset matériel pour arrêter le cœur avant que le firmware présent se lance. Sur la NUCLEO-G474RE, vérifiez que **JP3 (T_RST)** est en place. [Modes de connexion STM32CubeProgrammer](https://dev.st.com/stm32cube-docs/prog/2.23.0/en/docs/markup/CubeProg_Command_Lines.html#connect) · [Manuel Nucleo UM2505](https://www.st.com/resource/en/user_manual/dm00556337-stm32g4-nucleo64-boards-mb1367-stmicroelectronics.pdf#page=7)

## Commander un doigt

1. Cliquer sur **Connecter**, puis sélectionner **PALM** ou **LITTLE**. Le PC vérifie l’identifiant du firmware avant d’ouvrir une session de commande.
2. Puissance moteur coupée, cliquer sur **Charger l’encodeur**. Avec le doigt en position ouverte, cliquer directement sur **Définir 0° doigt ouvert**.
3. Réutiliser les limites enregistrées ou renseigner la course du doigt. Pour mesurer la course initiale à la main, utiliser **Relever l’angle**, vérifier le sens du comptage et conserver une marge avant les butées physiques. Les limites doivent inclure 0°. Cliquer sur **Enregistrer et appliquer** pour conserver le profil du doigt.
4. Une fois les niveaux électriques, la polarité et l’alimentation vérifiés, cocher **Câblage et alimentation vérifiés** puis cliquer sur **Armer**. Saisir un angle et choisir **Aller à l’angle**. Pour la première mise en service, utiliser une petite consigne avec une alimentation à courant limité.
5. À l’arrivée, le PID maintient la position. **Retour à 0°** utilise le zéro déjà défini. **Arrêter** coupe les sorties et libère le doigt. Pour commander l’autre doigt, le sélectionner, préparer son zéro et l’armer.

Les profils de `profiles.json` conservent séparément le PWM max, la course et la rampe de chaque doigt. Le bouton **Réglages avancés** permet aussi de régler les sens, le rapport, le PID et la détection de défaut. En l’absence de `profiles.json`, l’application initialise le PWM max à **5 %** et la rampe à **18 °/s** et **9 °/s²**. Le réglage du PWM couvre **0 à 100 %** et l’interface ramène les valeurs saisies en dehors de cette plage à 0 ou 100 %. Les réglages s’appliquent depuis l’interface lorsque le banc est désarmé. Le zéro mécanique est à refaire après reconnexion, après un changement du profil encodeur ou après effacement d’un défaut.

Les angles sont mesurés à la **sortie du réducteur**. Le profil initial utilise **12 périodes par tour moteur**, le décodage **×4** et le rapport **61:1**, soit **2 928 comptes par tour de sortie** nominal. Comparer les comptes à un déplacement de sortie connu sur chaque axe. Par exemple, 90° correspondent à environ 732 comptes. Les gains PID initiaux sont des valeurs d’essai à valider sur le montage. [Fiche MOONS’](https://www.moonsindustries.com/p/dcu10025-coreless-brushed-dc-motors/dcu10025p12-s104%26rs10-12%26pg10c-0064-000004611185000352)

**ARRÊT D’URGENCE** mémorise un défaut. Après correction de sa cause, cliquer sur **Effacer le défaut**, recharger l’encodeur, refaire le zéro puis armer. Le STM32 coupe les sorties si la liaison disparaît. Les angles limites sont appliqués dans le firmware et la limitation de courant est assurée par l’alimentation de laboratoire.

**Courbes / CSV** affiche la position, la consigne de rampe, la cible finale et le PWM. Chaque session enregistre les deux axes et l’origine des défauts dans un fichier horodaté dans `recordings/`. Le sélecteur de la fenêtre de courbes permet de revoir PALM ou LITTLE, depuis la session ou un CSV enregistré.

## Réglages PID

Les profils PALM et LITTLE de `profiles.json` utilisent les valeurs suivantes.

| Paramètre | PALM | LITTLE |
| --- | ---: | ---: |
| Kp (%/°) | 12 | 12 |
| Ki (%/(°·s)) | 5 | 5 |
| Kd (%·s/°) | 0 | 0 |
| Limite intégrale (% PWM) | 40 | 40 |
| Filtre de dérivée (s) | 0,02 | 0,02 |

Pour saisir les valeurs manuellement, sélectionner l’axe et ouvrir **Réglages avancés**. Une fois les valeurs saisies, cliquer sur **Retour aux réglages**, puis sur **Enregistrer et appliquer**.

## Vérification logicielle

```powershell
python tests/run_tests.py
```

Le banc réutilise le support Nucleo, les pilotes et la bibliothèque PID/encodeur de `wrist-bench/` à la compilation. Il faut garder les deux dossiers dans le même dépôt. Le firmware du banc PALM/LITTLE et son protocole résident dans `palm-little-bench/firmware/`.
