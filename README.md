> **Current HW flow:** boot homing/init → SYNC/HELLO/ACK-or-NACK → streaming WORK. Remote stop/restart commands are ignored; heartbeat loss restarts handshake and local motor faults stop all motors. See [current protocol](docs/HANDSHAKE.md), [grip actions](docs/GRIP_ACTIONS.md), and [code audit](docs/CODE_AUDIT.md). SIM v2 remains separate.

# N-Pulse — firmware mono-carte STM32G474QET6

État maintenu au **9 octobre 2026, lot 6**. Le banc PC exécute maintenant une
boucle SIM fermée avec le **vrai contrôleur/PID/safety C** et un modèle fictif de
huit rotors. Les deux profils démarrent inactifs. HW reste désarmé : ADC/OPAMP off,
aucun caller d'armement/activation/calibration active, aucun démarrage PWM/HRTIM.
Les gains, mappings et calibrations HW ne sont pas modifiés par le lot 6.

## Reproduire la boucle SIM sans matériel

Avec Python 3.9+ et GCC natif PC dans PATH, depuis la racine :

```powershell
python tools/run_simulation.py
```

Compile les modules C de production, exécute **26 scénarios**, les contrôles
codec/hôte et les sondes sanitizer. Aucun ROS2/Gazebo, pyserial/protobuf,
compilateur ARM ou port physique requis. Critère modèle : huit objectifs 0,30–0,65 rad,
erreur <0,02 rad après 5 s ; résultat mesuré sur PC : maximum 0,00011994 rad.
STOP annule l'actionnement en conservant l'inertie. Pertes de liaison/feedback
et watchdog du modèle sont testés ; aucune reprise automatique après reconnexion.

[Guide court et commandes](docs/SIMULATION_QUICKSTART.md) ·
[Rapport lot 6 et contrat SIM v2](docs/SIMULATION_LOT6.md) ·
[Trace CSV générée](build/simulation/trace.csv) ·
[Résultats JSON générés](build/simulation/results.json).
Ces résultats décrivent un modèle fictif ; les rotors 5/6 ne prouvent pas la
mécanique différentielle du poignet.

| Périmètre | Testé PC | Compilé STM32 | UART réel | Gazebo/ROS2 | Moteurs réels |
|---|---|---|---|---|---|
| Boucle SIM / STOP / pertes | Oui, 26 scénarios | SIM oui, ELF inspecté | Non | Non | Non |
| Client / mapping effort | Oui, transports virtuels et logique pure | Sans objet | Non | Non, imports seulement | Non |
| Invariants HW / lots 1–5 | Oui, frontières matérielles simulées | HW oui, ELF inspecté | Non | Sans objet | Non |

ASan/UBSan : skips, runtimes indisponibles localement. Codec Python HW optionnel :
skip, protobuf absent. Les tests C/C++ de production et les scénarios sans sanitizer
passent. Les marges de pile/CPU/latences matérielles restent à mesurer.

## Compiler et vérifier les profils STM32

GNU Make, ARM GCC et Python dans PATH ; wrappers PowerShell conservés.
GNU Make 3.81 fonctionne ici ; l'ancien MinGW Make échoue avec INTERNAL readdir.

```powershell
.\build.ps1 -Rebuild
.\build-sim.ps1 -Rebuild
python tests/startup/run_tests.py
python tests/safety/run_tests.py
python tests/comms/run_tests.py
python tests/outputs/run_tests.py
python tools/verify_startup_build.py
python tests/safety/verify_build.py
python tests/comms/verify_build.py
python tests/outputs/verify_build.py
python tests/startup/test_build_modes.py
```

| Profil | ELF canonique | Alias compatible |
|---|---|---|
| HW | `build/HW/n-pulse.elf` | `Debug/N-PULSE FIRMWARE.elf` |
| SIM | `build/SIM/n-pulse.elf` | `Debug/SIM/N-PULSE FIRMWARE.elf` |

Objets et flags isolés ; alternance HW → SIM → HW/Debug testée, 140 objets
inchangés et alias HW préservé. `flash.ps1` reste limité au SN explicite et à
l'ELF HW canonique avec manifeste cohérent. Même son DryRun énumère les sondes :
aucun appel au programmeur réel dans ce lot ; tests avec faux programmeur seulement.
Le chargement SIM futur relève d'une procédure séparée, sans élargir ce script.

## Communication et contrôle

UART4 unique, PC10 TX/PC11 RX, 115200 8N1. HW conserve `AA / longueur u8 /
protobuf DeviceMessage`, Hello proto_ver=1 et session fraîche pour les actions,
sans chemin d'armement. SIM v2 utilise `A5 5A / 02 / type / longueur / payload /
CRC16`, RX et activation **virtuelle** explicites. Sélection du parser au build,
aucune auto-détection HW/SIM et aucune compatibilité avec SIM v1/CRC8.

Session/configuration → mesures fraîches → récupération conditionnelle si besoin
→ armement virtuel → nouvelles mesures → activation → cible nouvelle.
La sortie échangée est le pourcentage signé issu du PID, pas une position à
publier dans Gazebo. STOP inhibe localement, invalide consignes et générations,
priorise le TX et révoque le run ; un watchdog propre au modèle couvre un STOP
non livré, une trame en vol ou la mort du bridge. La réception/activation SIM
ne peut relever SLEEP ni démarrer les sorties physiques ; preuves ELF et pièges PC.

Lire [MOTOR_STATUS](docs/MOTOR_STATUS.md), [lot 6](docs/SIMULATION_LOT6.md),
[lot 5](docs/ROBUSTNESS_LOT5.md), [lot 1](docs/STARTUP_LOT1.md),
[lot 2](docs/SAFETY_LOT2.md), [lot 3](docs/COMMS_LOT3.md) et [lot 4](docs/OUTPUTS_LOT4.md).
Les anciens constats RX SIM déconnectée sont historiques. Les prérequis du prochain
lot HW et la checklist désarmée sont détaillés dans le rapport lot 6.

## Archive documentaire

Les descriptions suivantes sont conservées pour l'historique deux-cartes. Leurs
commandes de flash/calibration, mappings et affirmations de fonctionnement ne sont
pas des instructions applicables à la carte QET6 actuelle.

<details>
<summary>Ancien README — historique, non applicable au bring-up actuel</summary>

﻿# N-Pulse STM32G474 Firmware

> **Migration carte unique STM32G474QET6 — lots 1 à 4 :**
> voir [docs/STARTUP_LOT1.md](docs/STARTUP_LOT1.md) pour les corrections,
> les validations et la procédure sur carte désarmée. GNU Make reste utilisé :
> `./build.ps1 -Rebuild` produit HW, `./build-sim.ps1 -Rebuild` produit SIM
> dans des objets séparés. L'acquisition de courant est désactivée par défaut.
> Voir aussi [SAFETY_LOT2](docs/SAFETY_LOT2.md), [COMMS_LOT3](docs/COMMS_LOT3.md)
> et [OUTPUTS_LOT4](docs/OUTPUTS_LOT4.md). Les moteurs restent désarmés.
> `flash.ps1` exige maintenant `-SerialNumber <SN>` ; `-DryRun` affiche la cible
> et la commande sans connexion SWD, écriture ni reset. Seul `build/HW/n-pulse.elf`
> avec son manifeste de compilation est accepté.
> Les descriptions de deux cartes, du strap PC0, de la calibration et les
> anciennes instructions de flash ci-dessous sont historiques pour cette migration.

Firmware embarqué pour la prothèse de main N-Pulse (STM32G474RET6 / Nucleo-G474RE).
Main 8 moteurs (doigts + paume + **poignet différentiel** 2 moteurs couplés),
**2 cartes** (motherboard + daughterboard) qui exécutent le **même binaire** —
le rôle master/slave est décidé par le strap `PC0` (flottant = master,
GND = slave).

---

## 🚀 Démarrage rapide historique (obsolète)

> ✅ **Plus aucun submodule** : `comm-stack` et `EmbeddedProto` sont
> versionnés directement ici. Un `git clone` simple suffit pour compiler.

### Prérequis (une fois)

| Outil | Pour |
|-------|------|
| **ARM GCC** (`arm-none-eabi-gcc`) | compiler |
| **STM32CubeProgrammer** | flasher (`flash.ps1`) |
| **Python 3** + `pip install pyserial protobuf` | scripts host |
| 2 Nucleo-G474 + moteurs/encodeurs | câblage : [docs/wiring.md](docs/wiring.md) |

Les chemins outils sont codés en dur (Windows) dans `build.ps1`/`flash.ps1`.

### Cloner, compiler, flasher

```powershell
git clone https://github.com/N-Pulse/ARM-SOFT-Firmware
cd ARM-SOFT-Firmware
pip install pyserial protobuf
.\build.ps1     # -> Debug\N-PULSE FIRMWARE.elf
.\flash.ps1     # flashe TOUTES les Nucleo branchees (meme binaire)
```

### Choisir un mode — toggle en haut de `Core/Src/main.c`

```c
/* #define WRIST_ENCODER_TEST */   // lecture seule des encodeurs locaux
/* #define MOTOR_CALIB_MODE   */   // calibration closed-loop par moteur
```

| Mode | Toggle (main.c) | Script host |
|------|-----------------|-------------|
| **Pipeline normale** (proto + sécurité anti-butée) | les 2 commentés | `python tools\send_action.py --port COM6 --action close --listen 5` |
| **Calibration** (auto-home, course/moteur) | `MOTOR_CALIB_MODE` | `python fw\comm-stack\PyUART\motor_calib.py --com COMx` |
| **Test encodeurs** (lecture) | `WRIST_ENCODER_TEST` | `python fw\comm-stack\PyUART\wrist_test.py --com COMx` |

Après tout changement de toggle : `.\build.ps1` puis `.\flash.ps1`.

`COM6` doit être le VCP de la **motherboard** (master) ; elle forwarde aux
moteurs de la daughterboard via USART3.

### Sécurité anti-butée (toujours active en pipeline normale)

Si un moteur force contre une butée (l'encodeur n'avance plus), il est
**coupé en ~180 ms** → protège les câbles. Conséquence : tout moteur dont
l'encodeur n'est pas câblé sera coupé rapidement (volontaire).

### Guides détaillés

- **[docs/CALIBRATION.md](docs/CALIBRATION.md)** — calibration pas à pas (reproductible)
- **[docs/wiring.md](docs/wiring.md)** — pinout / câblage moteurs & encodeurs
- **[docs/control_pipeline.md](docs/control_pipeline.md)** — architecture pipeline

> ⚠️ Le closed-loop complet n'existe pour l'instant qu'en **mode
> calibration**. La pipeline normale a la sécurité anti-butée (anti-casse)
> mais pas encore l'arrêt pile à l'angle calibré (étape suivante).

---

> ℹ️ **Les sections ci-dessous sont la doc d'architecture détaillée et
> sont partiellement historiques** (antérieures au poignet différentiel,
> à la calibration closed-loop et au retrait des submodules). Se référer au début de ce README et au rapport ROBUSTNESS_LOT5 pour l’état maintenu.

## 🎯 Vue d'ensemble du projet

Ce firmware implémente le système de contrôle pour une prothèse de main robotique, permettant de traduire les intents utilisateur (issues d'une interface BMI - Brain-Machine Interface) en commandes de moteurs. Le code a été conçu pour fonctionner en mode **hardware** (contrôle de vrais moteurs) ou en mode **simulation** (intégration avec ROS2/Gazebo).

**État actuel :** ✅ Le code compile avec succès et est prêt pour les tests. Nous visons à terme de pouvoir flasher le code sur la carte et de tester avec la simulation ROS2.

## 🏗️ Architecture et Solutions Apportées

### Architecture en Couches

Le firmware suit une architecture modulaire en couches qui permet une séparation claire des responsabilités :

```
┌─────────────────────────────────────────────────────────────┐
│                    BMI/CAN/UART Input                       │
└───────────────────────┬─────────────────────────────────────┘
                        │
┌───────────────────────▼─────────────────────────────────────┐
│  1. Communication Layer (fw/comm/)                          │
│     - Acquisition des intents                               │
│     - File d'attente FreeRTOS                               │
│     - Heartbeat timeout pour sécurité                       │
└───────────────────────┬─────────────────────────────────────┘
                        │
┌───────────────────────▼─────────────────────────────────────┐
│  2. Application Layer (fw/app/)                             │
│     - IntentRouter : Routage des intents                    │
│     - Traitement à 100 Hz                                   │
│     - Mapping intents → poses                               │
└───────────────────────┬─────────────────────────────────────┘
                        │
┌───────────────────────▼─────────────────────────────────────┐
│  3. Motor Map (fw/motors/motor_map/)                        │
│     - Poses canoniques (OPEN, CLOSED, PINCH, POINT)         │
│     - Blending proportionnel                                │
│     - Configuration par tables (pas de code)                │
└───────────────────────┬─────────────────────────────────────┘
                        │
┌───────────────────────▼─────────────────────────────────────┐
│  4. Safety Layer (fw/motors/motor_control/motor_safety.*)   │
│     - Filtrage des commandes                                │
│     - Limites de position                                   │
│     - Rate limiting                                         │
│     - Contrôle de force (FSR)                               │
└───────────────────────┬─────────────────────────────────────┘
                        │
┌───────────────────────▼─────────────────────────────────────┐
│  5. Motor API (fw/motors/motor_control/)                    │
│     - Interface unifiée Motor_SetTarget()                   │
│     - Abstraction backend                                   │
└───────────────────────┬─────────────────────────────────────┘
                        │
         ┌──────────────┴──────────────┐
         │                             │
┌────────▼────────┐         ┌─────────▼─────────┐
│  Backend SIM    │         │  Backend HW       │
│  (ROS2/UART)    │         │  (PWM/FOC/ADC)    │
└─────────────────┘         └───────────────────┘
```

### Solutions Clés Apportées

#### 1. **Abstraction du Backend Moteur**

**Problème :** Comment tester le firmware sans matériel tout en gardant la compatibilité avec le hardware final ?

**Solution :** Implémentation d'une abstraction de backend avec deux implémentations :
- **`motor_backend_sim.c`** : Communique avec ROS2 via USB CDC pour la simulation
- **`motor_backend_hw.c`** : Préparé pour le contrôle direct des moteurs (PWM/FOC)

Le code de contrôle reste **identique** dans les deux modes, seul le backend change à la compilation via le flag `SIM_MODE=1`.

```c
// Interface unifiée (motor_backend.h)
void MotorBackend_SetTarget(motor_id_t id, float position, uint8_t speed);
void MotorBackend_Flush(void);
void MotorBackend_OnFeedback(const motor_feedback_t *feedback);
```

**Avantages :**
- Développement et tests sans matériel
- Validation de l'algorithme de contrôle avant intégration hardware
- Transition transparente entre simulation et hardware

#### 2. **Système de Sécurité Multi-Niveaux**

Le firmware intègre plusieurs mécanismes de sécurité :

- **Filtrage des commandes** : Limites de position, rate limiting
- **Contrôle de force** : Surveillance des capteurs FSR pour éviter les surpressions
- **Watchdog** : Vérification du heartbeat BMI (100 ms) et ROS2
- **Arrêt d'urgence** : `MotorSafety_RequestStop()` bloque toutes les commandes

```c
// Exemple : Filtrage d'une commande
bool MotorSafety_FilterCommand(motor_id_t id, float *position, uint8_t *speed);
// - Applique les limites de position
// - Limite la vitesse de changement
// - Réduit la force si FSR dépasse le seuil
```

#### 3. **Routage d'Intents avec Blending**

Le `IntentRouter` traduit des intents haut niveau (OPEN_HAND, CLOSE_HAND, PINCH, POINT) en positions articulaires via un système de **blending proportionnel**.

**Poses stockées dans des tables :**
- `MOTOR_POSE_OPEN` : Main ouverte
- `MOTOR_POSE_CLOSED` : Main fermée
- `MOTOR_POSE_PINCH` : Pince
- `MOTOR_POSE_POINT` : Pointage

Le blending permet un contrôle proportionnel : `strength` de 0 à 100% détermine l'interpolation entre OPEN et la pose cible.

#### 4. **Architecture FreeRTOS**

Le firmware utilise FreeRTOS pour une exécution temps réel :

- **ControlTask** (100 Hz) : Traite les intents et met à jour les moteurs
- **SafetyTask** (50 Hz) : Surveille les fautes et applique les arrêts
- **TelemetryTask** (1 Hz) : Émet les diagnostics (heap, stack, état sécurité)
- **CommTask** : Gère la communication série (mode simulation)

## 📡 Stack de Communication (COM Stack)

### Architecture de Communication

Le firmware implémente une stack de communication complète permettant l'échange bidirectionnel de données :

```
┌─────────────────────────────────────────────────────────────┐
│                    Application Layer                         │
│              (IntentRouter, Motor Control)                   │
└───────────────────────┬─────────────────────────────────────┘
                        │
┌───────────────────────▼─────────────────────────────────────┐
│                   Transport Layer                            │
│          (Framing, CRC, Heartbeat, Watchdog)                │
└───────────────────────┬─────────────────────────────────────┘
                        │
┌───────────────────────▼─────────────────────────────────────┐
│                    Physical Layer                            │
│      USB CDC (Mode SIM) ou PWM/ADC (Mode HW)                │
└─────────────────────────────────────────────────────────────┘
```

### Protocole de Communication Série (Mode Simulation)

Un protocole série robuste a été conçu pour la communication entre le STM32 et le bridge ROS2 :

#### Format de Frame

```
[0xAA] [Version] [MsgID] [Length] [Payload...] [CRC8]
```

- **Sync byte** : `0xAA` pour la synchronisation
- **Version** : `0x01` (version actuelle)
- **Message ID** : Identifiant du type de message
- **Length** : Longueur du payload
- **Payload** : Données du message
- **CRC-8** : Vérification d'intégrité (polynôme 0x1D)

#### Messages STM32 → ROS2

| ID  | Nom                | Description                                    |
|-----|--------------------|------------------------------------------------|
| 0x01| SET_JOINT_TARGETS  | Commandes de position pour les moteurs         |
| 0x02| ALL_STOP           | Arrêt d'urgence                                |

**Payload SET_JOINT_TARGETS :**
```
[heartbeat_counter:u16][joint_count:u8][repeat {
    joint_id:u8,
    position_q15:i16,    // Position en format Q15 (-32767 à +32767)
    speed_pct:u8         // Vitesse 0-100%
}]
```

#### Messages ROS2 → STM32

| ID  | Nom            | Description                                      |
|-----|----------------|--------------------------------------------------|
| 0x10| JOINT_FEEDBACK | Positions/vitesses des joints depuis Gazebo     |
| 0x11| FSR_FEEDBACK   | Forces mesurées par les capteurs FSR            |
| 0x12| HEARTBEAT_ACK  | Acquittement du heartbeat                        |

**Payload JOINT_FEEDBACK :**
```
[joint_count:u8][repeat {
    joint_id:u8,
    position_q15:i16,
    velocity_q15:i16
}]
```

### Mécanismes de Sécurité dans la COM Stack

1. **Heartbeat** : Le STM32 envoie un compteur de heartbeat avec chaque commande (100 Hz)
2. **Watchdog ROS2** : Si >3 heartbeats consécutifs manqués, le bridge émet `ALL_STOP`
3. **Timeout BMI** : Si aucun intent n'arrive pendant 100 ms, sécurité activée
4. **CRC** : Vérification d'intégrité sur chaque frame

### Format Q15 pour les Positions

Les positions sont encodées en format **Q15** (nombre fixe 16 bits) pour optimiser la communication série :

#### Qu'est-ce que le format Q15 ?

**Q15** est un format de nombre fixe (fixed-point) où :
- On représente un nombre décimal sur **16 bits signés** (int16_t)
- La plage est **-32767 à +32767**
- Ces valeurs représentent des positions normalisées entre **-1.0 et +1.0**
- **1 bit de signe** + **15 bits de précision** = Q15

**Avantages :**
- ✅ **Économie de bande passante** : 16 bits (2 octets) au lieu de 32 bits (4 octets) pour un float
- ✅ **Précision suffisante** : ~0.00003 de précision (32767 niveaux)
- ✅ **Pas de virgule flottante** : Conversion rapide, compatible avec des systèmes sans FPU

#### Où est-il implémenté ?

**1. Dans le firmware C (`fw/motors/motor_control/motor_backend_sim.c`) :**

```c
#define SIM_POSITION_RANGE_RAD 3.1415926f  // Plage: -π à +π radians

// Conversion float (radians) → Q15 (pour envoi)
static int16_t float_to_q15(float value)
{
    // Normalise entre -1.0 et +1.0 (par rapport à π)
    float normalized = value / SIM_POSITION_RANGE_RAD;
    if (normalized > 1.0f) normalized = 1.0f;
    else if (normalized < -1.0f) normalized = -1.0f;
    
    // Multiplie par 32767 pour obtenir la valeur Q15
    return (int16_t)lrintf(normalized * 32767.0f);
}

// Conversion Q15 → float (radians) (pour réception)
static float q15_to_float(int16_t raw)
{
    // Dénormalise : divise par 32767 puis multiplie par π
    return ((float)raw / 32767.0f) * SIM_POSITION_RANGE_RAD;
}
```

**2. Utilisation lors de l'envoi de commandes (ligne 428) :**

```c
// Convertit la position float en Q15 avant l'envoi
int16_t position_q15 = float_to_q15(s_pending_cmds[i].position);

// Encode sur 2 octets (little-endian)
payload[offset++] = (uint8_t)(position_q15 & 0xFFU);        // Byte bas
payload[offset++] = (uint8_t)((position_q15 >> 8U) & 0xFFU); // Byte haut
```

**3. Utilisation lors de la réception de feedback (ligne 308) :**

```c
// Décode 2 octets en Q15 (little-endian)
int16_t pos_raw = (int16_t)((payload[offset + 1U] << 8U) | payload[offset]);
offset += 2U;

// Convertit Q15 → float
feedback.position = q15_to_float(pos_raw);
```

**4. Dans le bridge ROS2 Python (`tools/ros2_bridge/serial_bridge.py`) :**

Les mêmes conversions sont implémentées côté Python pour maintenir la compatibilité :

```bash
cd "$NPULSE_REPO/simulation/ros2_ws"
source /opt/ros/jazzy/setup.bash
source install/setup.bash
export GZ_SIM_RESOURCE_PATH="$PWD/install/prosthesis_description/share${GZ_SIM_RESOURCE_PATH:+:$GZ_SIM_RESOURCE_PATH}"
ros2 launch prosthesis_description gazebo.launch.py
```

Wait for the hand to appear and the controllers to activate. Keep this terminal open. Run only one Gazebo instance for this test.

## 5. Terminal 2: launch the bridge

Set `NPULSE_REPO` in this terminal, then:

```bash
cd "$NPULSE_REPO"
source /opt/ros/jazzy/setup.bash
source simulation/ros2_ws/install/setup.bash
python3 tools/ros2_bridge/sim_bridge_v2.py --port /dev/ttyACM0 --board --verbose
```

This is the command supplied for the final working bridge. It requires the latest `sim_bridge_v2.py` with `--verbose` support, not an earlier version with the same filename. Use the actual serial port if different.

Expect a bridge-ready message. Keep this terminal open. Do not run the old bridge at the same time or open a serial monitor on the same port.

## 6. Terminal 3: send movement requests

Set `NPULSE_REPO` in this terminal, then:

```bash
source /opt/ros/jazzy/setup.bash
source "$NPULSE_REPO/simulation/ros2_ws/install/setup.bash"
```

Send one request at a time and observe the response before sending the next.

| Value | Movement |
|---|---|
| 0 | Open |
| 1 | Close |
| 2 | Pinch |
| 3 | Wrist right |
| 4 | Wrist left |

```bash
# Close
ros2 topic pub --once /firmware_intent std_msgs/msg/Int8 "{data: 1}"
```

```bash
# Open
ros2 topic pub --once /firmware_intent std_msgs/msg/Int8 "{data: 0}"
```

```bash
# Pinch
ros2 topic pub --once /firmware_intent std_msgs/msg/Int8 "{data: 2}"
```

```bash
cd Debug
make              # Mode hardware
make SIM_MODE=1   # Mode simulation
```

### Structure du Makefile

Le système de build utilise une structure modulaire :
- `Makefile` : Point d'entrée principal
- `Debug/makefile` : Généré par STM32CubeIDE, contient les règles de compilation
- `makefile.defs` : Définitions communes
- `makefile.init` : Initialisation
- `makefile.targets` : Cibles de build

## 📂 Structure du Projet

```
ARM-SOFT-Firmware/
├── Core/                    # Code généré par STM32CubeIDE
│   ├── Inc/                 # Headers HAL, FreeRTOS
│   ├── Src/                 # main.c, interruptions
│   └── Startup/             # Startup code ARM
│
├── Drivers/                 # Drivers STM32
│   ├── BSP/                 # Board Support Package
│   ├── CMSIS/               # CMSIS Core
│   └── STM32G4xx_HAL_Driver/
│
├── fw/                      # Firmware application
│   ├── app/                 # Couche application
│   │   ├── app.c/h          # Initialisation, App_Task
│   │   └── intent_router.c/h # Routage des intents
│   │
│   ├── comm/                # Communication (intents)
│   │   └── comm.c/h         # File d'attente, heartbeat
│   │
│   ├── motors/              # Contrôle moteurs
│   │   ├── motor_control/   # API moteurs, sécurité, backends
│   │   │   ├── motor_control.c/h
│   │   │   ├── motor_safety.c/h
│   │   │   ├── motor_backend.h
│   │   │   ├── motor_backend_sim.c  # Backend simulation
│   │   │   └── motor_backend_hw.c   # Backend hardware (TODO)
│   │   └── motor_map/       # Poses canoniques
│   │
│   ├── middleware/          # Middleware (préparé pour future expansion)
│   │   ├── framing/         # Formatage de frames
│   │   ├── icd/             # Interface Control Document
│   │   ├── telemetry/       # Télémétrie
│   │   └── transport/       # Transport layer
│   │
│   ├── bsp/                 # Board-specific (clocks, UART, etc.)
│   └── fw_drivers/          # Drivers firmware (current sense, etc.)
│
├── Middlewares/
│   └── Third_Party/
│       └── FreeRTOS-Kernel/ # FreeRTOS
│
├── tools/                   # Outils de développement
│   ├── ros2_bridge/         # Bridge ROS2
│   │   └── serial_bridge.py
│   └── test_*.py            # Scripts de test
│
├── docs/                    # Documentation
│   ├── SIMULATION_GUIDE.md
│   ├── control_pipeline.md
│   ├── sim_transport.md
│   └── ...
│
├── Debug/                   # Build output
│   └── N-PULSE FIRMWARE.elf
│
├── build-sim.ps1           # Script build simulation
├── build.ps1               # Script build hardware
└── README.md               # Ce fichier
```

## ✅ État Actuel du Projet

### Ce qui fonctionne

✅ **Compilation** : Le code compile avec succès en mode simulation et hardware  
✅ **Architecture modulaire** : Séparation claire des couches  
✅ **Backend simulation** : Communication série complète avec ROS2  
✅ **Système de sécurité** : Filtrage, limites, watchdog  
✅ **Routage d'intents** : Mapping intents → poses avec blending  
✅ **FreeRTOS** : Tâches configurées (Control, Safety, Telemetry)  
✅ **Bridge ROS2** : Implémentation complète du bridge Python  
✅ **Protocole série** : Frames avec CRC, heartbeat, parsing robuste  

### Ce qui est prévu / En cours

🔜 **Tests hardware** : Flasher le code sur la carte STM32G474  
🔜 **Tests simulation** : Intégration complète avec Gazebo/ROS2  
🔜 **Backend hardware** : Implémentation du contrôle PWM/FOC réel  
🔜 **Intégration BMI** : Connexion avec l'interface BMI pour intents réels  
🔜 **Tests de validation** : Tests de bout en bout (BMI → Simulation)  

## 🚀 Prochaines Étapes

1. **Flasher le firmware sur la carte** :
   - Utiliser STM32CubeProgrammer pour flasher `Debug/N-PULSE FIRMWARE.elf`
   - Vérifier que la carte démarre correctement
   - Tester la communication USB CDC

2. **Tester avec la simulation ROS2** :
   - Lancer Gazebo avec le modèle de la prothèse
   - Démarrer le bridge ROS2 : `python tools/ros2_bridge/serial_bridge.py --port COMx`
   - Envoyer des intents (manuellement ou via script) et observer le mouvement dans Gazebo

3. **Valider le pipeline complet** :
   - BMI → STM32 (intents)
   - STM32 → ROS2 Bridge (commandes)
   - Gazebo → ROS2 Bridge (feedback)
   - ROS2 Bridge → STM32 (feedback)
   - STM32 → Safety Layer (vérifications)

4. **Implémenter le backend hardware** :
   - Configuration des timers PWM
   - Intégration des drivers FOC
   - Lecture des encodeurs/ADC

## 📚 Documentation Complémentaire

- `docs/SIMULATION_GUIDE.md` : Guide détaillé pour utiliser le mode simulation
- `docs/control_pipeline.md` : Description du pipeline de contrôle (BMI → Moteurs)
- `docs/sim_transport.md` : Spécifications techniques du protocole série
- `docs/MOTOR_STATUS.md` : État d'implémentation des backends moteurs
- `docs/TEST_ARCHITECTURE.md` : Architecture de tests

## 🔗 Technologies Utilisées

- **STM32G474RET6** : Microcontrôleur ARM Cortex-M4
- **FreeRTOS** : Système d'exploitation temps réel
- **STM32 HAL** : Hardware Abstraction Layer
- **ROS2** : Framework robotique (pour simulation)
- **Gazebo** : Simulateur physique 3D
- **Python 3** : Bridge ROS2 et scripts de test
- **USB CDC** : Communication série virtuelle

## 📝 Notes de Développement

- Le firmware est développé pour être portable entre simulation et hardware
- L'architecture modulaire permet un développement parallèle par équipe
- Les tests peuvent être effectués sans matériel grâce au mode simulation
- Le protocole série est robuste avec CRC et heartbeat pour la sécurité

---

**Projet N-Pulse** - Firmware STM32 pour Prothèse de Main Robotique

</details>


# Simulation 2026: native C firmware, ROS 2 and Gazebo

This guide describes the current whole-hand **closed-loop simulation** on branch **`integration/sim-new`**. It replaces the older board/serial-bridge procedure for this native simulation path.

## What runs where

- **Ubuntu computer or VM:** runs Gazebo, ROS 2 Jazzy and the native C firmware control logic. No physical prosthesis board is required.
- **Native firmware:** C control code compiled for the computer, with a simulated hardware boundary. It defines motor targets, runs the PID and retains firmware fault checks; it is not a full STM32/electronics emulator.
- **ROS controller (`LockstepHandController`):** passes measured Gazebo positions to C and converts signed motor commands (%) into joint torques. C control runs every 10 simulated milliseconds.
- **Manual console or external ROS client:** supplies movement requests. It does not calculate the PID output or provide joint feedback.

```text
Movement request → C target → C PID → motor command (%) → joint torques → Gazebo
                                ↑                                       |
                                └──── measured motor coordinates ───────┘
```

The old Python control bridge is not used. The ROS/Gazebo bridge still carries auxiliary topics such as clock/sensors. Both manual commands and automatic tests use the same C PID closed loop.

## Requirements

- **Ubuntu 24.04**, **ROS 2 Jazzy**, **Gazebo Harmonic**.
- Native C/C++ compiler, CMake, Python 3, colcon and rosdep.
- ROS dependencies declared in both `npulse_sim_control/package.xml` and `prosthesis_description/package.xml` under `simulation/ros2_ws/src/`.
- Matplotlib for plots; VS Code is optional for editing.
- GitHub access to this repository.

Reference environment: Ubuntu 24.04 ARM64 inside UTM on macOS. Run all commands **inside Ubuntu**, not on the Mac. Other environments have not been validated here.

**Not required for this native path:** STM32 board, ST-Link, flashing, ARM cross-compiler, PySerial or a USB/UART connection. Do not follow the old board-flashing instructions for this guide.

## Software setup — first use

### 1. Install ROS 2 and build tools

On a new Ubuntu installation, first follow the [official ROS 2 Jazzy Ubuntu installation](https://docs.ros.org/en/jazzy/Installation/Ubuntu-Install-Debs.html), including configuring the ROS apt repository and installing `ros-jazzy-desktop`. Keep this project's Jazzy/Harmonic versions; do not substitute another ROS distribution.

Once the ROS apt repository is configured:

```bash
sudo apt update
sudo apt install -y \
  git build-essential cmake \
  python3-colcon-common-extensions python3-rosdep python3-matplotlib \
  ros-jazzy-desktop ros-jazzy-ros-gz \
  ros-jazzy-gz-ros2-control ros-jazzy-ros2-controllers
```

Jazzy and Harmonic are a supported pairing; see the [official ROS/Gazebo installation guide](https://gazebosim.org/docs/harmonic/ros_installation/).

If rosdep has **never** been initialized on this Ubuntu machine:

```bash
sudo rosdep init
```

Skip that command if rosdep is already initialized. Project dependencies are installed in step 3 below.

On a new Ubuntu VM, first follow the official [ROS 2 Jazzy Ubuntu installation instructions](https://docs.ros.org/en/jazzy/Installation/Ubuntu-Install-Debs.html), including repository setup. Then install the simulation/build packages:

```bash
sudo apt update
sudo apt install -y \
  git build-essential cmake \
  python3-colcon-common-extensions python3-rosdep python3-matplotlib \
  ros-jazzy-ros-gz ros-jazzy-gz-ros2-control ros-jazzy-ros2-controllers
```

Jazzy and Harmonic are a supported pair; use the matching ROS packages rather than mixing Gazebo versions. See [Gazebo's ROS installation guide](https://gazebosim.org/docs/harmonic/ros_installation/).

Initialize rosdep **only if it has not already been initialized on this machine**:

```bash
sudo rosdep init
```

### 2. Get the repository

For a **new checkout only**, when `~/ARM-SOFT-sim-new` does not already exist:

```bash
cd ~
git clone --branch integration/sim-new https://github.com/N-Pulse/ARM-SOFT-Firmware.git ARM-SOFT-sim-new
```

All following commands use `~/ARM-SOFT-sim-new`. If you already cloned elsewhere, replace that path consistently. Do not clone over an existing folder or discard uncommitted work to update it.

### 3. Install project dependencies

```bash
cd ~/ARM-SOFT-sim-new/simulation/ros2_ws
source /opt/ros/jazzy/setup.bash
rosdep update
rosdep install --from-paths src --ignore-src -r -y --rosdistro jazzy
```

ROS, Gazebo and toolchains are installed dependencies, not bundled software. `build/`, `install/` and `log/` are generated locally; do not copy them from another machine. Preserve the simulation licenses and attribution under `simulation/LICENSE/`.

## Repository and files to edit

All paths below are relative to the repository root. Edit source files, never generated files under `build/` or `install/`.

```text
fw/                                                   Shared firmware C sources
simulation/ros2_ws/src/npulse_sim_control/
    src/lockstep_hand_controller.cpp                   ROS/physics/native C adapter
    src/hand_api.c.inc                                 Native command/feedback boundary
    msg/HandCommand.msg                               External command definition
    msg/HandState.msg                                 Telemetry definition
simulation/ros2_ws/src/prosthesis_description/
    config/prosthesis_hand_lockstep.yaml               Manual/automatic mode, CSV directory
    launch/gazebo_hand_lockstep.launch.py              Current launch entry point
    worlds/prosthesis_hand_zero_gravity.sdf            Gravity and world
    model/prosthesis_hand_lockstep.urdf.xacro           Links, joints, masses, geometry references
    model/gazebo_hand_lockstep.xacro                   Gazebo configuration
    meshes/                                           3D geometry
tools/sim_hand.py                                    Manual keyboard commands + heartbeat
tools/generate_wholehand_core.py                     Simulation PID gains
tools/plot_hand_feedback.py                          Plot generation
tools/example_hand_test.py                           Example custom ROS test
```

## Configure the operating mode

**Edit this exact source file:**
`simulation/ros2_ws/src/prosthesis_description/config/prosthesis_hand_lockstep.yaml`

Open it in VS Code:

```bash
cd ~/ARM-SOFT-sim-new
code simulation/ros2_ws/src/prosthesis_description/config/prosthesis_hand_lockstep.yaml
```

Inside the existing `fw_hand_controller` section, edit these entries; keep all other parameters:

```yaml
fw_hand_controller:
  ros__parameters:
    automatic_test: false
    test_csv_directory: "/tmp/npulse-hand-feedback"
```

- **`false` — manual/external commands:** use the manual console below. This still uses the full closed loop.
- **`true` — automatic test:** use the automatic-test instructions below. Movement fields from external messages are ignored; the controller chooses its own test sequence.

The checked-in YAML enables automatic testing and contains Margaux's CSV path. Change that path to a writable directory on your machine for automatic tests. The manual console instead uses its own `--csv` path.

**Gravity file:** `simulation/ros2_ws/src/prosthesis_description/worlds/prosthesis_hand_zero_gravity.sdf`. The validated bench uses `<gravity>0 0 0</gravity>` (currently committed). Changing the filename does not change gravity.

After editing either file: stop the old launch with Ctrl+C, rebuild using the build commands below and restart Gazebo. Changing `automatic_test` after controller configuration does not switch its cached operating mode.

## Build the native firmware and simulation

```bash
cd ~/ARM-SOFT-sim-new/simulation/ros2_ws
source /opt/ros/jazzy/setup.bash
colcon build --symlink-install --packages-select npulse_sim_control prosthesis_description --cmake-force-configure
```

Continue only after success. `get_value() is deprecated` warnings in the older actuator controller do not indicate build failure.

## Terminal 1 — launch Gazebo

```bash
cd ~/ARM-SOFT-sim-new/simulation/ros2_ws
source /opt/ros/jazzy/setup.bash
source install/setup.bash
export GZ_SIM_RESOURCE_PATH="$PWD/install/prosthesis_description/share${GZ_SIM_RESOURCE_PATH:+:$GZ_SIM_RESOURCE_PATH}"
ros2 launch prosthesis_description gazebo_hand_lockstep.launch.py
```

Keep this terminal open and Gazebo playing. Run only one instance. In terminal 2, check:

```bash
cd ~/ARM-SOFT-sim-new
source /opt/ros/jazzy/setup.bash
source simulation/ros2_ws/install/setup.bash
ros2 control list_controllers
ros2 param get /fw_hand_controller automatic_test
```

`joint_state_broadcaster` and `fw_hand_controller` (`LockstepHandController`) must be **active**. The parameter must match the operating mode selected in the YAML.

## Terminal 2 — send your own movements

Requires **`automatic_test: false` in `simulation/ros2_ws/src/prosthesis_description/config/prosthesis_hand_lockstep.yaml`**, followed by rebuild/restart. Run:

```bash
cd ~/ARM-SOFT-sim-new
source /opt/ros/jazzy/setup.bash
source simulation/ros2_ws/install/setup.bash
python3 tools/sim_hand.py --limit 15 --csv /tmp/npulse-manual-hand.csv
```

Type commands at `hand-fw>` **one at a time**, observing each movement:

```text
start
status
open
close
pinch
index 20
middle 0 15
wrist_palm
wrist_dorsi
rest
stop
quit
```

- `start`: arm/enable and hold the measured starting pose. Wait for **phase 2** before sending movement commands.
- `NAME DEG [LIMIT]`: one motor target in degrees, e.g. `index 20`; optional command ceiling in %, e.g. `index 20 10` (20° with a 10% ceiling). Default ceiling is 15% with the launch command above. This percentage limits the motor command converted to torque; it is not a speed setting or a physical PWM waveform. Finger names: `thumb`, `index`, `middle`, `ring`, `little`. `wrist_x`, `wrist_y` are differential **motor** coordinates; use named intents for wrist movements.
- `rest`: retain current targets with PID active. `stop`: disable effort. `quit`: request STOP and close the console.
- In this console, `neutral` currently means HOLD_CURRENT, not the fixed firmware NEUTRAL pose.
- `pos` / `status`: inspect targets, measurements, output, phase and causes. **“Requested” confirms publication, not acceptance or convergence.** If stopped/faulted, inspect the cause before an explicit new `start`; there is no automatic recovery.

Keyboard movement commands:

```text
open          close          pinch
thumb_open    thumb_close
index_open    index_close
middle_open   middle_close
ring_open     ring_close
little_open   little_close
wrist_palm    wrist_dorsi
wrist_right   wrist_left
```

These shortcuts are implemented only in **`tools/sim_hand.py`**. They translate to the existing firmware intents; the C PID, ROS messages and internal intent names are unchanged. The previous `intent CLOSE_HAND` and `finger index 20` syntax remains accepted for compatibility.

`preserve_others: true` in the same YAML preserves unaffected targets for single-finger and wrist commands. Power/cylindrical grasp console aliases use CLOSE_HAND; they are not distinct force-controlled grasps.

## Terminal 2 — run the automatic movement test

Requires **`automatic_test: true` and a writable `test_csv_directory` in `simulation/ros2_ws/src/prosthesis_description/config/prosthesis_hand_lockstep.yaml`**, followed by rebuild/restart. **Do not run `sim_hand.py` concurrently.** Start once:

```bash
cd ~/ARM-SOFT-sim-new
source /opt/ros/jazzy/setup.bash
source simulation/ros2_ws/install/setup.bash
ros2 topic pub --once /fw_hand_controller/hand_command npulse_sim_control/msg/HandCommand "{enabled: true}"
```

The controller executes 19 stages covering the movements above, starting with HOLD_CURRENT and finishing with firmware NEUTRAL then STOP. Wait for `COMPLETE — STOP requested` in terminal 1. Each PASS checks all motor errors <2°, speed <0.05 rad/s and coupling shape error <2° for 0.5 simulated seconds, plus minimum dwell; these are bench criteria, not hardware specifications. The reported error is at validation, not the peak during motion.

The test is one-shot per activation. For a repeatable new trial, stop the launch with Ctrl+C and relaunch using the launch commands above. Repeating START after completion does not replay it. To stop a running test:

```bash
cd ~/ARM-SOFT-sim-new
source /opt/ros/jazzy/setup.bash
source simulation/ros2_ws/install/setup.bash
ros2 topic pub --once /fw_hand_controller/hand_command npulse_sim_control/msg/HandCommand "{enabled: false}"
```

STOP/fault stops immediately; it does not return to NEUTRAL first. The launch prints the exact automatic CSV path.

## Measurements, plots and simulation gains

Plot the manual CSV (for an automatic run, replace the input path with the one printed by the controller):

```bash
cd ~/ARM-SOFT-sim-new
python3 tools/plot_hand_feedback.py /tmp/npulse-manual-hand.csv --motor index --output /tmp/npulse-manual-plots
xdg-open /tmp/npulse-manual-plots/01_target_tracking.png
```

**CSV is an optional measurement recording for analysis**, containing time, targets, measured positions and motor commands. It is not an input to the PID and does not close the loop. The current console writes it automatically; no need to open it to control the hand.

The overview includes all eight motors; `--motor wrist_x` or another motor selects its detailed figure. PNG/PDF and metrics are generated locally. Do not combine recordings across simulation resets.

**Gain file:** `tools/generate_wholehand_core.py` → `SIM_PID_GAINS` (current reference: `{"kp": 5.0, "ki": 0.0, "kd": 1}`). Edit there, rebuild using the build commands above and restart. Overrides apply to a generated SIM copy. **Do not change `fw/motors/motor_control/motor_pid_config.c` for simulation tuning.**

For optional gain comparisons or timing measurements, close Gazebo first and run one tool at a time:

```bash
cd ~/ARM-SOFT-sim-new
source /opt/ros/jazzy/setup.bash
source simulation/ros2_ws/install/setup.bash
python3 tools/test_pid_sweep.py --help
python3 tools/check_sim_timing.py --help
```

## Create and run your own Python test

Use **`automatic_test: false` in `simulation/ros2_ws/src/prosthesis_description/config/prosthesis_hand_lockstep.yaml`**. Rebuild/restart using the build and launch commands above. Close `sim_hand.py`: only one operator may send commands at a time.

An example is provided in **`tools/example_hand_test.py`**. Copy it to your own file:

```bash
cd ~/ARM-SOFT-sim-new
cp -i tools/example_hand_test.py tools/my_hand_test.py
code tools/my_hand_test.py
```

Inside `main()`, change only the sequence under `EDIT YOUR TEST SEQUENCE HERE`, for example:

```python
hand.motor("index", 20)       # Degrees; other targets are preserved with preserve_others=true.
hand.motor("middle", 30, 10)  # 30 degrees, 10% command ceiling.
hand.move("open")
hand.move("close")
hand.move("pinch")
hand.move("wrist_palm")
```

Keep `hand.connect()`, `hand.start()` and the `finally`/STOP cleanup. `move()` accepts the same 17 named shortcuts as the console; `motor()` takes a motor name, angle in degrees and optional ceiling (default 15%). A named move retains the currently selected ceiling. Prefer named moves for the wrist.

In a second terminal, with Gazebo already running:

```bash
cd ~/ARM-SOFT-sim-new
source /opt/ros/jazzy/setup.bash
source simulation/ros2_ws/install/setup.bash
python3 tools/my_hand_test.py
```

The example checks that automatic mode is off, explicitly starts HOLD_CURRENT, publishes a heartbeat and waits for matching controller acknowledgements. Each movement waits for **all eight motor errors <2 degrees and speeds <0.05 rad/s for 0.5 simulated seconds**, with a 15-simulated-second / 40-wall-second deadline. It requests STOP on completion or error; a lost client is also covered by the controller's lease. STOP releases effort, it does not hold the final pose. It does not auto-rearm after a fault.

This is an example smoke test, not the full automatic suite: it does not check individual phalange shape, contact forces or physical grasping. Its Python logic is checked locally; run it on the ROS/Gazebo VM before using it for a demonstration.

**No direct calls into the C library are needed from your test.** It publishes `HandCommand` and reads `HandState` on the VM; the existing ROS controller feeds the native C firmware and applies its outputs to Gazebo. Another program can implement the same ROS contract below. A physical board needs its own transport adapter, which is not implemented.

## Input/output for an external ROS client

Use **manual mode** (see "Configure the operating mode"). There must be only one command owner; do not run the console beside another publisher.

- Input: `/fw_hand_controller/hand_command`, `npulse_sim_control/msg/HandCommand`.
- Output: `/fw_hand_controller/hand_state`, `npulse_sim_control/msg/HandState`.
- Definitions: `simulation/ros2_ws/src/npulse_sim_control/msg/HandCommand.msg` and `HandState.msg`.
- Reference publisher: **`tools/sim_hand.py`**, including its 50-ms heartbeat and timestamp/counter construction.

A custom publisher must provide a nonzero session, increment run on explicit START, increase sequence every publication, increase revision on each new command, and send fresh same-VM `time.monotonic_ns()` timestamps. Keep revision constant during heartbeat repetitions. Set enabled, limit (1..100) and all eight target entries. For named actions use zero target entries and the action IDs below; fields are not hardware packet IDs.

```text
0 OPEN_HAND       1 CLOSE_HAND      2 PINCH
3 ROTATE_WRIST_R  4 ROTATE_WRIST_L
5 THUMB_OPEN      6 THUMB_CLOSE
7 INDEX_OPEN      8 INDEX_CLOSE
9 MIDDLE_OPEN    10 MIDDLE_CLOSE
11 RING_OPEN     12 RING_CLOSE
13 LITTLE_OPEN   14 LITTLE_CLOSE
15 WRIST_PALM    16 WRIST_DORSI
```

Special actions: -3 HOLD_CURRENT, -2 real firmware NEUTRAL, -1 masked motor targets. For -1, `target_mask` selects motors and `targets` contains radians in order: thumb, index, middle, ring, little, wrist A, wrist B, palm. The adapter rejects nonfinite targets or any magnitude >2 radians. This sanity check is not a validated mechanical range.

The current manual operator lease is 500 wall ms. Keep publishing valid heartbeat messages (the console uses 20 Hz); loss stops actuation and requires explicit restart. A one-shot `{enabled: true}` with default fields works only for the automatic test, **not** manual control. A client should verify matching session/run, phase 2, armed/enabled state and command revision in HandState; acknowledgement is not convergence.


## Decoding → native firmware → Gazebo

The decoding adapter receives movement frames, checks their format and CRC,
and forwards the corresponding actions to the native C firmware through ROS.
The firmware PID controls the Gazebo hand using simulation feedback.

The decoding adapter was tested with a real STM32 sender over USB serial. See
[Gazebo haptics](docs/HAPTICS.md#gazebo-to-a-ble-haptics-receiver) for the BLE
feedback bridge from Gazebo to the Arduino receiver.

### Before starting

Follow the simulation installation instructions above.

Install the serial dependency:

```bash
sudo apt install python3-serial
```

In `simulation/ros2_ws/src/prosthesis_description/config/prosthesis_hand_lockstep.yaml`,
set:

```yaml
automatic_test: false
```

If you changed this setting, close the running simulation and rebuild:

```bash
cd ~/ARM-SOFT-sim-new/simulation/ros2_ws
source /opt/ros/jazzy/setup.bash

colcon build --symlink-install \
  --packages-select npulse_sim_control prosthesis_description
```

### 1. Start Gazebo

In a first terminal:

```bash
cd ~/ARM-SOFT-sim-new/simulation/ros2_ws
source /opt/ros/jazzy/setup.bash
source install/setup.bash

export GZ_SIM_RESOURCE_PATH="$PWD/install/prosthesis_description/share${GZ_SIM_RESOURCE_PATH:+:$GZ_SIM_RESOURCE_PATH}"

ros2 launch prosthesis_description gazebo_hand_lockstep.launch.py
```

Keep Gazebo playing. Do not run `sim_hand.py`, the automatic test or another
command publisher alongside the decoding adapter.

### 2. Choose a connection mode

Run the following commands in a second terminal.

#### Demo: no decoding board needed

```bash
cd ~/ARM-SOFT-sim-new
source /opt/ros/jazzy/setup.bash
source simulation/ros2_ws/install/setup.bash

python3 tools/decoding_sim_bridge.py \
  --demo --arm --limit 15
```

An internal simulated sender exchanges protocol frames and sends a predefined
movement sequence. Edit `codes` in `DemoStream`, inside
`tools/decoding_sim_bridge.py`, to change this sequence.
The last command is maintained after the sequence finishes.

#### Real decoding board over USB serial

Connect the board. If using UTM, pass the USB device through to Ubuntu.
Find its serial port:

```bash
cd ~/ARM-SOFT-sim-new
python3 -m serial.tools.list_ports -v
```

Replace `/dev/ttyACM0` below with the actual port.

**Full protocol, with handshake:**

```bash
cd ~/ARM-SOFT-sim-new
source /opt/ros/jazzy/setup.bash
source simulation/ros2_ws/install/setup.bash

python3 tools/decoding_sim_bridge.py \
  --port /dev/ttyACM0 --baud 115200 \
  --arm --limit 15 \
  --link-loss hold
```

The adapter sends SYNC, receives HELLO and replies ACK/NACK before accepting DATA.

**DATA-only integration mode, without handshake:**

Use this if the sender streams DATA but does not implement the handshake.
This was the mode used for the STM32 integration test.

```bash
cd ~/ARM-SOFT-sim-new
source /opt/ros/jazzy/setup.bash
source simulation/ros2_ws/install/setup.bash

python3 tools/decoding_sim_bridge.py \
  --port /dev/ttyACM0 --baud 115200 \
  --no-handshake \
  --arm --limit 15 \
  --link-loss hold
```

This mode sends no serial replies. DATA format and CRC checks remain active.

### Options

- `--demo`: use the internal simulated decoding sender.
- `--port DEVICE`: receive bytes from a real serial device instead of the demo.
- `--baud 115200`: serial baud rate; must match the sender.
- `--arm`: authorize activation of the native firmware and simulated movements.
- `--dry-run`: check communication and print actions without controlling Gazebo.
  Use instead of `--arm`; ROS and Gazebo are not required.
- `--no-handshake`: accept valid DATA directly, without SYNC/HELLO/ACK.
  Use with `--port`, not with `--demo`.
- `--limit 15`: cap the signed motor command at ±15%.
  This is converted into simulated torque, not a direct speed or angle limit.
- `--link-loss hold`: retain the last target if valid DATA stops arriving.
  The PID continues controlling that target.
- `--link-loss stop`: request STOP and exit after 160 ms without valid DATA.
- `--duration 12`: stop after 12 wall-clock seconds.
  Omit this option to run until Ctrl+C.

**Ctrl+C requests STOP.** In hold mode, loss of decoding messages retains the
target; this differs from stopping the adapter or losing its ROS heartbeat.

### Movement codes

The DATA class byte uses these exact values:

| Code | Movement |
|---|---|
| `0x80` | REST → firmware NEUTRAL pose |
| `0x40` | OPEN_HAND |
| `0x20` | CLOSE_HAND |
| `0x06` | PINCH |
| `0x10` | ROTATE_WRIST_L |
| `0x08` | ROTATE_WRIST_R |

REST commands the firmware NEUTRAL pose; it does not mean “hold the current pose”.
Individual finger commands and wrist flexion are not included in this decoding
message mapping.

### DATA format

Each DATA frame contains seven bytes:

```text
0x10 | sequence | 0x04 | status | movement code | CRC low | CRC high
```

CRC: CRC-16/CCITT-FALSE, calculated over the first five bytes.
Status values: `0x01` normal, `0x02` warning, `0x03` error.
The adapter reports status changes; status alone does not currently block motion.

Send DATA periodically, including when the movement remains unchanged.
The expected inactivity timeout is 160 ms.
Repeated identical commands maintain communication without restarting the target.
Movement changes less than 50 ms after the previous accepted change may be ignored.

### Checking communication

For a DATA-only sender, test without moving the hand:

```bash
cd ~/ARM-SOFT-sim-new

python3 tools/decoding_sim_bridge.py \
  --port /dev/ttyACM0 --baud 115200 \
  --no-handshake --dry-run --duration 12
```

Expected output includes `ACTION` and `DRY ROS command`.
With Gazebo enabled, `ROS requested` confirms that an action was submitted,
not that the target position has already been reached.

Common messages:

- `data_before_work`: DATA arrived before the handshake completed.
  For a DATA-only sender, use `--no-handshake`.
- `bad_length` or CRC errors: check frame format, serial settings and USB interface.
- `unknown_class`: movement code is not in the supported mapping.
- `LINK_TIMEOUT`: no valid DATA was received within 160 ms.
- `Write timeout`: check that the selected interface accepts protocol writes.
  Use `--no-handshake` only when intentionally testing a DATA-only sender.

Only one program should open the serial port at a time.

### Current validation scope

Real STM32 → USB serial → ROS → native C firmware → Gazebo movements
has been demonstrated in DATA-only mode with hold-on-link-loss behaviour.

The complete handshake with the real sender remains to be tested.
The simulation currently uses zero gravity and simplified, uncalibrated mechanics.


## Troubleshooting

- **The predefined sequence runs instead of your command:** edit `automatic_test: false` in `simulation/ros2_ws/src/prosthesis_description/config/prosthesis_hand_lockstep.yaml`, rebuild and fully restart the launch. Confirm with `ros2 param get /fw_hand_controller automatic_test` after sourcing the workspace.
- **A controller stays unconfigured:** read Terminal 1. With automatic testing, an unwritable `test_csv_directory` prevents configuration; replace the account-specific path in the same YAML. Also check the build and joint configuration.
- **No matching subscription / no telemetry:** wait for an active controller, source this checkout's installed workspace, and ensure all terminals use the same ROS domain.
- **“Requested” but no movement:** inspect `status`. Phase 2, armed and enabled indicate an active run; publication alone is not acceptance. Inspect stop causes before explicit restart; do not bypass guards to hide a failure.
- **Hand invisible / duplicate controllers:** check the resource path and stop old launch processes. Closing the GUI alone can leave the server running. Use Ctrl+C in the launch terminal before starting again.
- **Automatic START does nothing after a completed test:** the sequence is one-shot. Fully stop/relaunch for a fresh trial.
- **VM is slower than real time:** control follows simulation time. RTF and end-to-end input latency are different measurements; use the timing tool rather than assuming real-time performance.

## Current validation and limits

- Reported VM tests cover all eight motor coordinates: individual fingers, whole-hand opening/closing, pinch pose, wrist rotation and flexion, in zero gravity.
- Mechanics, tendon/phalange coupling, masses and command-to-torque conversion are provisional. Real hardware may hold its pose unpowered; that passive mechanism is not reproduced accurately. Zero-gravity success is not gravity validation.
- `start` holds the pose measured at that moment, including a drooped pose if gravity has moved the hand. `stop` releases effort; it does not return to a safe pose or hold it.
- A PINCH or CLOSE_HAND pose is not proof of a successful contact grasp or validated haptic feedback.
- Simulation gains are separate from hardware gains. Native control tests do not validate board electronics, physical UART/encoders, hardware scheduling or anatomical motion limits.
- A gain sweep compares different gains **with feedback active in every trial**; it is not a with/without-feedback experiment.
- The keyboard shortcuts were tested on the VM. The new `example_hand_test.py` has local logic checks only and still needs a full ROS/Gazebo run. Do not claim every setup step was validated on a fresh machine.
