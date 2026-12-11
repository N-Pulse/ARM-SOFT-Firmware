# Brochage PALM / LITTLE

Ce câblage utilise une **NUCLEO-G474RE / STM32G474RET6** et un module **L298N** à deux canaux. Carte vue de dessus, USB ST-LINK en haut, **CN7** est le grand connecteur extérieur gauche et **CN10** celui de droite. Le numéro derrière le GPIO correspond à la broche du STM32 en boîtier LQFP64. [Manuel UM2505, figures 18–19 et tableaux 16–17](https://www.st.com/resource/en/user_manual/dm00556337-stm32g4-nucleo64-boards-mb1367-stmicroelectronics.pdf) · [Fiche STM32G474](https://www.st.com/resource/en/datasheet/stm32g474re.pdf)

| Axe | Signal | STM32 | Emplacement Nucleo | Connexion |
| --- | --- | --- | --- | --- |
| PALM | PWM `TIM4_CH1` | PB6 · 59 | **CN10-17** ou **D10** (`CN5-3`) | `ENB` du L298N |
| PALM | Direction 1 | PC6 · 38 | **CN10-4** | `IN3` du L298N |
| PALM | Direction 2 | PC8 · 40 | **CN10-2** | `IN4` du L298N |
| PALM | Encodeur A `TIM2_CH1` | PA0 · 12 | **CN7-28** ou **A0** (`CN8-1`) | RS10 broche 3 via l’adaptateur |
| PALM | Encodeur B `TIM2_CH2` | PA1 · 13 | **CN7-30** ou **A1** (`CN8-2`) | RS10 broche 4 via l’adaptateur |
| LITTLE | PWM `TIM4_CH2` | PB7 · 60 | **CN7-21** | `ENA` du L298N |
| LITTLE | Direction 1 | PC4 · 22 | **CN10-34** | `IN1` du L298N |
| LITTLE | Direction 2 | PC5 · 23 | **CN10-6** | `IN2` du L298N |
| LITTLE | Encodeur A `TIM3_CH1` | PA6 · 20 | **CN10-13** ou **D12** (`CN5-5`) | RS10 broche 3 via l’adaptateur |
| LITTLE | Encodeur B `TIM3_CH2` | PA7 · 21 | **CN10-15** ou **D11** (`CN5-4`) | RS10 broche 4 via l’adaptateur |
| Commun | Masse | GND | **CN7-20** ou **CN7-22** | GND du L298N, des encodeurs, de l’adaptateur et des alimentations |
| Commun | 3,3 V | — | **CN7-16** | Alimentation de l’adaptateur de niveau |
| PC | Série 115 200 bauds, 8N1 | PA2 · 14 / PA3 · 17 | **USB ST-LINK CN1**, liaison interne LPUART1 | Câble USB vers le PC |

Avec les ponts de soudure d’origine, **SB33** et **SB3** sont fermés pour PC4 et PC5 sur le connecteur Morpho. **SB21** est ouvert pour libérer PA0. **SB17** et **SB23** sont fermés pour que les PA2/PA3 internes atteignent le ST-LINK. **SB12**, **SB20**, **SB18** et **SB22** sont ouverts. Le PWM est à **20 kHz** sur les deux canaux. [Manuel UM2505, §7.6.5 et §7.7](https://www.st.com/resource/en/user_manual/dm00556337-stm32g4-nucleo64-boards-mb1367-stmicroelectronics.pdf#page=24)

## Moteurs, encodeurs et alimentations

Le tableau RS10 suit le faisceau catalogue à connecteur Hirose **HIF3BA-10D-2.54R**. Avant de câbler, repérer le détrompeur et vérifier la correspondance avec chaque faisceau réel. Les positions 7 à 10 ne sont pas assignées dans la table RS10 du catalogue. [Catalogue MOONS’, RS10 p. 54](https://www.ipcmotion.com/resources/motion-control/slotless-coreless-motors/slotless-brushless-dc-motors/Coreless-Slotless.pdf#page=54)

| Broche RS10 | Fonction | Côté PALM | Côté LITTLE |
| --- | --- | --- | --- |
| 1 | Moteur + | L298N `OUT3` | L298N `OUT1` |
| 2 | Alimentation encodeur | +5 V régulé | +5 V régulé |
| 3 | Encodeur A | Adaptateur puis PA0 | Adaptateur puis PA6 |
| 4 | Encodeur B | Adaptateur puis PA1 | Adaptateur puis PA7 |
| 5 | Référence encodeur | Masse commune | Masse commune |
| 6 | Moteur − | L298N `OUT4` | L298N `OUT2` |

- Alimentez la Nucleo par USB ST-LINK. Reliez le **13 V moteur** à `VS` du L298N et son retour à la masse commune. Reliez un **5 V régulé** à l’alimentation des encodeurs et à l’entrée logique 5 V du module L298N. Vérifiez au préalable le rôle du cavalier du régulateur sur votre module et isolez son régulateur embarqué lorsque le 5 V est fourni de l’extérieur. [Fiche L298, alimentation logique et entrées](https://www.st.com/resource/en/datasheet/l298.pdf)
- Adaptez les quatre voies A/B vers 3,3 V. Le `SN74LVC125A` peut recevoir jusqu’à 5,5 V à ses entrées. Alimentez-le en 3,3 V, reliez ses quatre `/OE` à GND et placez un condensateur de 100 nF près de son alimentation. Acheminez chaque signal via une paire entrée `A` / sortie `Y` distincte de l’adaptateur. Vérifiez le type de sortie du RS10 et ajoutez un rappel adapté si le faisceau fournit une sortie à collecteur ouvert. Validez les niveaux bas/haut sur les quatre entrées du STM32. [Fiche TI SN74LVC125A](https://www.ti.com/product/SN74LVC125A)
- Retirez les cavaliers `ENA` et `ENB`. Placez un rappel à la masse de **10 kΩ** sur chacun des deux signaux d’activation et vérifiez que les deux restent bas pendant un reset, lors du flash et sans USB. Vérifiez la limite matérielle de courant de l’alimentation avant d’appliquer la puissance moteur. Le moteur catalogue est donné pour **12 V**, **188 mA en régime nominal** et **370 mA au blocage**. [Fiche MOONS’](https://www.moonsindustries.com/p/dcu10025-coreless-brushed-dc-motors/dcu10025p12-s104%26rs10-12%26pg10c-0064-000004611185000352)

## Premier essai sur table

1. Avec `VS` coupé, vérifiez les tensions d’alimentation, le repérage A/B et l’état bas de `ENA`/`ENB`. Vérifiez que les comptes ne varient que sur le doigt déplacé. Avec 61:1 et 12 périodes, une rotation de sortie de 90° donne environ 732 comptes après décodage ×4.
2. Réglez le signe encodeur pour faire augmenter l’angle dans le sens voulu. Vérifiez qu’une commande moteur positive accroît l’angle mesuré et ajustez **Sens moteur** si nécessaire. Le premier déplacement doit être petit et rester à distance des butées.
3. Mesurez chaque course de sortie et choisissez les limites avec une marge mécanique. Contrôlez au scope que le PWM apparaît sur le seul canal armé et que les deux `EN` retombent lors d’un changement de sélection, d’un arrêt, d’un reset ou d’une perte USB.
