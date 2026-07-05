# Cours — Jalon 2 : Swaptions, modèle de Bachelier et SABR shifté

*Document pédagogique accompagnant le code de `eurates/vol/` et `eurates/instruments/swaption.py`. Objectif : que chaque ligne de code soit défendable en entretien, et que tu comprennes pourquoi ce jalon est le prérequis obligatoire du pricing CMS (jalon 3).*

---

## 0. Où on en est, et pourquoi ce jalon

Le jalon 1 a construit le **prix du temps** : les courbes de discount et de projection permettent de pricer tout instrument *linéaire* (swap, FRA, dépôt) — linéaire au sens où son payoff est une fonction affine des taux, donc son prix ne dépend que des forwards, pas de leur incertitude.

Le jalon 2 introduit le **prix de l'incertitude**. Dès qu'un payoff est convexe (une option, mais aussi — c'est le point clé pour la suite — un taux CMS payé à une date qui n'est pas sa date "naturelle"), le prix dépend de toute la distribution du taux futur, pas seulement de sa moyenne. L'objet de marché qui encode cette distribution, c'est le **cube de swaptions**.

Pourquoi c'est indispensable pour ton steepener CMS 30Y–2Y : au jalon 3, on montrera qu'un flux CMS se réplique statiquement par un portefeuille de swaptions *sur un continuum de strikes*. Il faut donc être capable de produire une vol cohérente pour n'importe quel strike, y compris très loin de la monnaie et y compris négatif. C'est exactement ce que fait le SABR shifté calibré de ce jalon.

---

## 1. La swaption : l'option de base du monde des taux

### 1.1 Définition et payoff

Une **swaption payeuse** de strike K, d'expiry T, sur un swap de tenor τ (ex. "1Y×10Y" : expiry 1 an, swap 10 ans) donne le droit d'entrer à la date T dans un swap où l'on **paie** le fixe K contre Euribor 6M. On l'exerce si le taux de swap S(T) observé à l'expiry est supérieur à K. La valeur d'exercice est la PV du swap, soit :

```
V(T) = A(T) · max(S(T) − K, 0)        (payeuse)
V(T) = A(T) · max(K − S(T), 0)        (receveuse)
```

où **A(T) = Σᵢ τᵢ P(T, Tᵢ)** est l'**annuité** du swap sous-jacent (la PV d'1 point de base payé sur la jambe fixe — d'où son autre nom, *PV01 de la jambe fixe*).

### 1.2 Le marché EUR en pratique

Trois conventions à connaître absolument (questions de screening classiques) :

- **Cotation en vols normales**, en bp/an. Un trader dit "la 1Y×10Y traite à 84 bp" : cela signifie que le marché price un écart-type *absolu* du taux de swap 10Y de 84 bp à horizon 1 an. Pas de vol lognormale (Black) en EUR depuis que les taux ont pu être négatifs.
- **Le cube** : les quotes s'organisent en (expiry × tenor × strike), les strikes étant exprimés en offsets par rapport à l'ATM (ATM ± 25, 50, 100, 200 bp). L'ATM est de très loin le point le plus liquide.
- **Physical vs cash settlement** : la swaption physique livre le swap ; la cash-settled paie une soulte calculée par une formule d'annuité forfaitaire (IRR flat). L'EUR a historiquement traité en cash, mais la formule cash créait des incohérences d'arbitrage (le fameux "cash-physical basis"), et le standard a migré vers le physique autour de 2018–2020. Notre code price le cas physique — le cas théoriquement propre.

---

## 2. La mesure annuité et le modèle de Bachelier

### 2.1 Le changement de numéraire (l'idée la plus importante du jalon)

Le taux de swap forward s'écrit S(t) = PV_float(t) / A(t) : c'est un **ratio d'actifs traités**. Or la théorie générale du pricing dit : *tout ratio d'actif traité sur numéraire est une martingale sous la mesure associée à ce numéraire*. En prenant l'annuité A comme numéraire, on obtient la **mesure annuité** Qᴬ, sous laquelle :

```
S(t) est une martingale, et    V_swaption(0) = A(0) · Eᴬ[(S(T) − K)⁺]
```

Tout le problème du pricing de swaption se réduit donc à : *quel modèle pour la loi de S(T) sous Qᴬ ?* Pas de drift à estimer — la structure martingale est un cadeau du changement de numéraire. C'est LA réponse attendue si on te demande "comment price-t-on une swaption proprement ?".

### 2.2 Bachelier : le mouvement brownien arithmétique

Le modèle le plus simple compatible : **dS = σ_N dW**. Alors S(T) ~ N(S(0), σ_N²T) et l'espérance se calcule en fermé :

```
Eᴬ[(S(T) − K)⁺] = (F − K)·Φ(d) + σ_N√T·φ(d),     d = (F − K)/(σ_N√T)
```

avec F = S(0) le forward. Trois formules dérivées à retenir par cœur :

- **ATM** : prix = A·σ_N·√T / √(2π) ≈ 0.4·A·σ_N·√T. Permet de convertir de tête un prix en vol et inversement — les traders le font en continu.
- **Parité payeuse/receveuse** : Payer − Receiver = A·(F − K). C'est le swap forward lui-même. (Testée dans `test_bachelier_payer_receiver_parity`.)
- **Vega** : ∂V/∂σ_N = A·√T·φ(d), identique payeuse/receveuse, maximal ATM.

### 2.3 Pourquoi normal et pas lognormal (Black) en taux ?

1. **Taux négatifs** : le lognormal impose S > 0 ; le normal autorise tout ℝ. Décisif depuis 2015 en EUR.
2. **Le bon "invariant" empirique** : les mouvements de taux quotidiens sont plus proches d'être *additifs* (±5 bp que le taux soit à 1% ou 4%) que *proportionnels*. La vol normale est donc plus stable dans le temps et à travers les strikes que la vol Black.
3. **Cohérence de cotation** : le desk pense P&L en bp de taux ; une vol en bp/an s'y branche directement (règle du pouce : vol quotidienne ≈ σ_N/√252 — 84 bp/an ≈ 5,3 bp/jour).

---

## 3. Le smile : pourquoi un seul σ ne suffit pas

Si Bachelier était le vrai modèle, la vol implicite serait la même à tous les strikes. En pratique, on observe :

- un **skew** : les strikes bas (receveuses OTM) traitent à vol plus haute — le marché price qu'une baisse des taux s'accompagne d'une hausse de la volatilité (flight-to-quality, convexité des books) ;
- une **curvature** (le "sourire" proprement dit) : les deux ailes traitent au-dessus de l'ATM — le marché price des queues de distribution plus épaisses que la gaussienne.

Le smile est la *traduction en langage Bachelier* d'une distribution non gaussienne de S(T). Ce qu'on demande à un modèle de smile :

1. **Interpoler** entre les strikes cotés et **extrapoler** au-delà, sans arbitrage (densité positive) ;
2. Donner une **dynamique** : comment le smile bouge quand le forward bouge (crucial pour les grecques) ;
3. Être **parcimonieux** : peu de paramètres, chacun interprétable, calibration stable jour après jour.

SABR est devenu le standard de marché parce qu'il coche ces trois cases avec seulement trois paramètres libres.

---

## 4. SABR : le modèle

### 4.1 Dynamique

Sous la mesure annuité (donc sans drift), avec un **shift** s pour autoriser les taux négatifs :

```
d(F + s) = α (F + s)^β dW₁
dα       = ν α dW₂,           d⟨W₁,W₂⟩ = ρ dt
```

C'est un modèle à **volatilité stochastique** : α est lui-même diffusif. Lecture des paramètres — le "mental model" à réciter :

| Paramètre | Rôle sur le smile | Intuition |
|---|---|---|
| **α** (alpha) | niveau global → fixe l'ATM | "combien de vol" |
| **β** (beta) | backbone : comment l'ATM bouge avec F | β=0 : ATM insensible au niveau des taux (normal pur) ; β=1 : ATM proportionnel (lognormal) |
| **ρ** (rho) | skew (pente du smile) | corrélation taux/vol ; ρ<0 : vol monte quand les taux baissent |
| **ν** (nu) | curvature (les ailes) | vol-de-vol : queues épaisses |
| **s** (shift) | domaine : F > −s | extension technique post-taux-négatifs |

### 4.2 Pourquoi fixer β ?

β et ρ produisent des effets *presque colinéaires* sur un smile donné : un skew observé peut s'expliquer par β bas ou par ρ négatif, et une calibration libre des deux est instable (les deux paramètres "se battent"). Le marché fixe donc β par convention — 0.5 est le standard EUR — et laisse le skew entièrement porté par ρ. La différence entre β et ρ n'apparaît que dans la *dynamique* (le backbone : comment l'ATM se déplace quand F bouge), pas dans le fit statique. Question d'entretien très classique.

**Nuance à connaître** : β pilote le backbone du *modèle*. Empiriquement, on peut estimer β en régressant ln(σ_ATM) sur ln(F) en série temporelle — mais la pratique reste de le fixer.

### 4.3 Le shift

Avec s = 3%, le domaine devient F > −3% : le modèle price des strikes à −1% ou −2% sans broncher (test `test_shift_allows_negative_strikes` — et le test vérifie aussi que *sans* shift, le modèle refuse un strike négatif). Le shift est une convention de desk, pas un paramètre calibré : il faut le choisir assez grand pour couvrir les strikes traités, et le garder *fixe* (le changer revient à changer de modèle et casse la comparabilité des paramètres dans le temps).

---

## 5. La formule de Hagan

### 5.1 L'idée de la dérivation (à savoir raconter en 60 secondes)

Le SABR n'a pas de solution fermée. Hagan, Kumar, Leśniewski et Woodward (2002) appliquent une **expansion en perturbation singulière** pour petit temps : on développe la densité de transition autour de la trajectoire déterministe, en traitant ε = ν²T comme petit paramètre. Le résultat est une **formule fermée approximative pour la vol implicite** directement — pas pour le prix. C'est ce qui a fait le succès du modèle : calibration et pricing instantanés, là où un modèle à vol stochastique demande normalement du numérique lourd.

### 5.2 La formule (version vol normale, celle du code)

Avec Fₛ = F+s, Kₛ = K+s, L = ln(Fₛ/Kₛ) :

```
σ_N(K) = α·(FₛKₛ)^(β/2) · [1 + L²/24 + L⁴/1920] / [1 + (1−β)²L²/24 + (1−β)⁴L⁴/1920]
         · (ζ/x̂(ζ)) · {1 + [β(β−2)/24 · α²/(FₛKₛ)^(1−β)
                            + ρβνα/(4(FₛKₛ)^((1−β)/2))
                            + (2−3ρ²)ν²/24] · T}

ζ = (ν/α)·(FₛKₛ)^((1−β)/2)·L,      x̂(ζ) = ln[(√(1−2ρζ+ζ²) + ζ − ρ)/(1−ρ)]
```

Lecture par blocs (c'est comme ça qu'il faut la mémoriser) :
- **α·(FₛKₛ)^(β/2)** : le niveau, déformé par le backbone ;
- **le ratio de polynômes en L²** : correction de strike-dependence du CEV ;
- **ζ/x̂(ζ)** : le cœur stochastique — c'est ce facteur qui crée skew et curvature (il vaut 1 ATM, d'où l'implémentation par série de Taylor quand ζ→0 pour éviter le 0/0 numérique — regarde le code) ;
- **le facteur {1 + [...]·T}** : correction d'ordre 1 en temps.

### 5.3 Les limites (les connaître vaut autant que connaître la formule)

1. **C'est une expansion petit-temps** : la précision se dégrade pour les longues expiries et les gros ν (typiquement νT grand).
2. **Arbitrage dans les ailes** : la densité implicite par la formule (∂²C/∂K², Breeden-Litzenberger) peut devenir **négative** pour les strikes très bas — le défaut le plus documenté de Hagan. Corrections connues : Obłój (2008), les approches PDE de Hagan et al. (2014) "arbitrage-free SABR", la solution exacte à corrélation nulle d'Antonov. Pour notre usage (réplication CMS avec troncature documentée du mesh de strikes), la formule standard suffit, mais il faudra savoir dire *pourquoi* on tronque — c'est précisément à cause de ce défaut d'ailes.
3. À l'ATM exact, la formule brute est un 0/0 (ζ/x̂) : problème purement numérique, traité par développement limité.

---

## 6. La calibration : la stratégie "ATM-exact"

Pour chaque nœud (expiry × tenor) du cube, on a : le forward F (calculé sur nos courbes du jalon 1 — les deux jalons se branchent ici), la vol ATM cotée, et une strip de vols aux offsets. La calibration naïve — moindres carrés libres sur (α, ρ, ν) — fonctionne, mais le standard de place est plus malin :

**Étape 1 — α n'est pas une variable d'optimisation.** À K = F, la formule de Hagan se réduit à une équation **cubique en α** (regarde `alpha_from_atm` : les coefficients c₃, c₂, c₁ sortent directement du facteur {1+[...]T}). Pour tout couple (ρ, ν), on résout cette cubique (racines exactes via `np.roots`, on garde la plus petite racine réelle positive) : le smile calibré **passe exactement par le point ATM**, le plus liquide du marché. C'est le trick de West (2005).

**Étape 2 — moindres carrés sur (ρ, ν) seulement**, reparamétrés ρ = tanh(x₁) et ν = exp(x₂) pour transformer le problème contraint (ρ∈(−1,1), ν>0) en problème *non contraint* — l'optimiseur ne peut jamais sortir du domaine. Les résidus sont en bp de vol : la fonction objectif est littéralement "de combien de bp je rate le marché".

Pourquoi c'est mieux que le LSQ à 3 paramètres : (i) l'ATM est repriced exactement — un trader vérifiera ça en premier ; (ii) le problème 2D est beaucoup mieux conditionné (α et ν sont partiellement redondants sur le niveau) ; (iii) c'est plus rapide et plus stable jour après jour (paramètres qui ne "sautent" pas).

Le test `test_smile_calibration_recovers_parameters` valide le pipeline en boucle fermée : on génère un smile depuis des paramètres connus, on calibre, on doit retrouver (α, ρ, ν) à 1e-6 près. Sur données réelles le fit ne sera jamais exact (la RMSE devient un diagnostic de qualité) mais le mécanisme est validé.

---

## 7. Le cube : pourquoi interpoler les *paramètres* et pas les vols

Entre deux nœuds calibrés (ex. expiry 3Y, entre les nœuds 2Y et 5Y), il faut produire un smile. Deux options :

- **Interpoler les vols** strike par strike : simple, mais rien ne garantit que le smile interpolé soit atteignable par une diffusion — on peut créer de l'arbitrage butterfly/calendar *entre* les nœuds.
- **Interpoler les paramètres SABR** (α, ρ, ν, et le forward) bilinéairement en (expiry, tenor), puis évaluer Hagan : chaque point du cube expose un smile SABR complet et **intérieurement cohérent**. C'est notre choix (`VolCube.params_at`).

Ce choix est dicté par le jalon 3 : la réplication CMS demandera des vols sur un *continuum de strikes* à des (expiry, tenor) quelconques — typiquement (5Y, 30Y) et (5Y, 2Y) pour ton steepener. Seule l'interpolation paramétrique fournit ça proprement.

---

## 8. Ce que ce jalon prépare (le pont vers le CMS)

Aperçu du jalon 3 pour comprendre où tout ça s'emboîte. Un flux CMS paie S(T) — le taux de swap 30Y constaté en T — à une date de paiement unique, alors que le swap "naturel" paierait via son annuité. Ce décalage de numéraire crée un **ajustement de convexité** : E[S(T)] sous la mesure de paiement ≠ forward. Le résultat central (réplication statique, Carr-Madan appliqué aux taux) :

```
Le payoff CMS se réplique exactement par : le forward + une intégrale de
swaptions payeuses et receveuses sur tous les strikes K ∈ (−s, ∞)
```

Concrètement : l'ajustement de convexité est une **moyenne pondérée du smile entier**, avec un poids important sur les ailes. Voilà pourquoi ce jalon exigeait : (i) un modèle donnant une vol à *tout* strike (SABR), (ii) y compris négatif (shift), (iii) cohérent entre les strikes (paramétrique), (iv) et pourquoi la limite d'arbitrage des ailes de Hagan (§5.3) sera notre point de vigilance principal — l'intégrale de réplication est précisément sensible là où la formule est la plus fragile. Le graphe "prix du steepener vs corrélation" et le mesh de réplication documenté seront les livrables visibles.

---

## 9. FAQ d'entretien (réponses en deux phrases)

**Pourquoi le marché EUR cote en vols normales ?** Parce que les taux peuvent être négatifs (le lognormal l'interdit) et que les mouvements de taux sont empiriquement plus additifs que proportionnels — la vol normale en bp/an est l'invariant le plus stable et correspond au P&L en bp du desk.

**Que se passe-t-il avec un SABR non shifté quand F ou K devient négatif ?** (F+s)^β n'est plus défini (puissance non entière d'un nombre négatif) : le modèle n'a plus de sens. Le shift translate le domaine à F > −s ; c'est une convention fixée, pas un paramètre calibré.

**Pourquoi β = 0.5 et pas calibré ?** β et ρ sont quasi colinéaires sur un smile statique : les calibrer ensemble est instable. On fixe β par convention et le skew est porté par ρ ; β ne se distingue de ρ que par la dynamique (backbone).

**C'est quoi le backbone ?** La trajectoire de la vol ATM quand le forward bouge, à paramètres fixés : σ_ATM ≈ α·F^β au premier ordre. β=0 : ATM invariante en niveau ; β=1 : ATM proportionnelle.

**Le défaut principal de la formule de Hagan ?** C'est une expansion petit-temps dont la densité implicite peut devenir négative dans l'aile basse (arbitrage butterfly), surtout à longue expiry / gros ν. D'où les variantes arbitrage-free (Hagan 2014, Antonov) et, chez nous, la troncature documentée du mesh de réplication CMS.

**Pourquoi calibrer α sur l'ATM exactement ?** L'ATM est le point le plus liquide : le reprice exact est non négociable pour un trader. Techniquement, l'équation ATM est une cubique en α qu'on résout en fermé pour chaque (ρ, ν) de l'optimiseur — le problème devient 2D et bien conditionné.

**Payer 1Y×10Y ATM, vol 84 bp, annuité 8.5 : prix de tête ?** ≈ 0.4·A·σ√T = 0.4 × 8.5 × 84 bp × 1 ≈ 286 bp du notionnel (≈ 2.9%).

---

## 10. Exercices sur le code (à faire avant le jalon 3)

1. **Redémontre la parité** payeuse − receveuse = A(F−K) depuis les formules de Bachelier, puis retrouve le test correspondant.
2. **Trace la densité implicite** : ∂²C/∂K² par différences finies sur `bachelier.price` avec vols SABR, pour une expiry 10Y et ν doublé. Observe l'aile basse devenir négative — tu auras *vu* le défaut de Hagan au lieu de le citer.
3. **Backbone** : à paramètres fixés, bouge F de ±50 bp et trace σ_ATM(F) pour β ∈ {0, 0.5, 1}. Vérifie σ_ATM ≈ α·(F+s)^β.
4. **Casse la calibration** : mets ν initial à 5.0 dans `calibrate_smile` et vérifie que la reparamétrisation exp/tanh sauve la convergence. Comprends pourquoi.
5. **Question ouverte** : pourquoi interpole-t-on aussi le *forward* dans le cube, alors qu'on pourrait le recalculer exactement sur les courbes ? (Indice : cohérence avec les paramètres calibrés à ce forward-là ; en v2, on recalculerait tout au forward exact.)

---

## Références

- Hagan, Kumar, Leśniewski, Woodward (2002), *Managing Smile Risk*, Wilmott Magazine — LE papier ; la formule normale est l'éq. (A.30a).
- West (2005), *Calibration of the SABR model in illiquid markets* — le trick ATM-exact.
- Hagan, Kumar, Leśniewski, Woodward (2014), *Arbitrage-free SABR* — la réponse au défaut d'ailes.
- Andersen & Piterbarg, *Interest Rate Modeling* vol. I–III — la bible ; ch. sur les swap markets et le CMS pour le jalon 3.
