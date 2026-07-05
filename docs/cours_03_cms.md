# Cours — Jalon 3 : CMS, ajustement de convexité et le steepener 30Y–2Y

*Document accompagnant `eurates/cms/`. C'est le jalon qui transforme ta ligne de CV Marex en compétence démontrée : à la fin, tu sais pricer le produit que tu as pitché, et expliquer chaque étape.*

---

## 0. Le fil conducteur

Jalon 1 : les courbes donnent les **forwards** (espérances sous les bonnes mesures des instruments linéaires). Jalon 2 : le cube donne la **distribution** de chaque taux de swap à chaque horizon. Jalon 3 : on assemble. Deux problèmes nouveaux et distincts :

1. **Le problème de mesure** (le CMS "simple") : payer un taux de swap à une date qui n'est pas la sienne déforme son espérance — l'*ajustement de convexité*. Se résout avec le smile *d'un seul* taux.
2. **Le problème de dépendance** (le spread) : le payoff dépend de *deux* taux, et le marché vanille ne dit rien sur leur loi jointe. Il faut un paramètre nouveau — la corrélation — et une machinerie pour l'injecter : la copule.

Le steepener = les deux problèmes empilés.

---

## 1. Qu'est-ce qu'un produit CMS, et pourquoi ça existe

Un flux **CMS** (Constant Maturity Swap) paie à la date Tp le taux de swap S(T) constaté à la date de fixing T — par exemple le taux 30 ans constaté dans 5 ans, payé un an plus tard. Contrairement à un Euribor (taux court, payé à la fin de sa propre période), le CMS expose le client au **niveau du taux long** sans qu'il porte la duration d'un swap 30 ans.

Pourquoi les clients en veulent : un coupon indexé CMS 30Y monte quand les taux longs montent (protection contre la hausse des taux pour un assureur, par exemple) ; un coupon indexé sur le **spread CMS 30Y − CMS 2Y** paie quand la courbe est pentue — c'est un **pari sur la pente**, découplé du niveau. Le steepener classique : coupon = min(max(L·(S30 − S2), floor), cap), typiquement L = 4, floor = 0, cap = 5–8%. Le client vend implicitement de la corrélation et achète de la pente.

---

## 2. Le problème de convexité : une histoire de mesure, rien d'autre

### 2.1 Poser le problème proprement

La valeur du flux CMS est V = P(0,Tp)·E^{Tp}[S(T)] — espérance sous la **mesure Tp-forward** (numéraire P(t,Tp)). Or tout ce qu'on sait de S vient du jalon 2 : sous la **mesure annuité** Q^A, S est une martingale (E^A[S] = F) et sa loi est donnée par le smile. Les deux mesures diffèrent → **E^{Tp}[S] ≠ F**. L'écart est l'ajustement de convexité. Aucune mystique : c'est du changement de mesure.

Le théorème de Girsanov/Bayes donne la formule exacte :

```
E^{Tp}[S(T)] = E^A[ S(T) · w(S,·) ]   avec   w ∝ P(T,Tp)/A(T)
```

Le poids w — la densité de Radon-Nikodym — dépend en toute rigueur de toute la courbe en T. Intraitable tel quel.

### 2.2 Le mapping d'annuité (modèles "terminal swap rate")

L'approximation standard de place (Hagan 2003, *Convexity Conundrums*) : remplacer le ratio P(T,Tp)/A(T) par une fonction **déterministe du seul taux de swap**, G(S), construite en "bond math" sur courbe plate au niveau S :

```
G(S) = (1+S)^(−δ) / Σᵢ₌₁ⁿ (1+S)^(−i)        (jambe fixe annuelle, délai de paiement δ)
```

L'intuition à réciter : **G est croissante en S**. Quand les taux montent, l'annuité (duration ~n/2) perd plus de valeur que le paiement unique (duration δ) ; le ratio P/A monte. La mesure Tp surpondère donc les états de taux hauts → **E^{Tp}[S] > F : l'ajustement est positif**, et d'autant plus grand que la duration de l'annuité est longue. C'est le mécanisme, le signe, et l'ordre de grandeur, en trois phrases.

Avec le poids normalisé (pour que w soit une vraie densité) :

```
CMS rate = E^A[S·G(S)] / E^A[G(S)]
```

C'est exactement `cms_rate()` dans le code. Regarde les chiffres de la démo : à 5 ans d'expiry, l'ajustement du CMS 2Y est de 2 bp, celui du CMS 30Y de **51 bp** — le ratio des durations d'annuité en action.

### 2.3 La réplication statique : la formule ET le hedge

Reste à calculer E^A[f(S)] pour f quelconque. Résultat fondamental (Carr-Madan / Breeden-Litzenberger) : tout payoff européen se décompose en cash + forward + **continuum de calls et puts**. Notre implémentation utilise la version discrète, celle qu'un desk utilise vraiment : on approxime f par une fonction affine par morceaux sur un mesh de strikes, et *chaque cassure de pente de poids w au strike x est une position de w swaptions de strike x* :

```
E^A[f(S)] = f(F) + s_R·c(F) − s_L·p(F) + Σⱼ wⱼ·[c(xⱼ) ou p(xⱼ)]
```

où c(x), p(x) sont des prix Bachelier avec **la vol SABR au strike x** — le cube du jalon 2 est consommé ici, strike par strike. Deux points à valoriser en entretien :

- **La réplication est une recette de couverture, pas juste une formule.** Les poids wⱼ sont les notionnels du portefeuille de swaptions qui réplique (donc hedge) le flux CMS. Un desk CMS est structurellement un gros acheteur d'ailes de swaptions — tu sais maintenant pourquoi.
- **L'ajustement est dominé par les ailes du smile.** E^A[S·G(S)] charge les états extrêmes (G convexe amplifie). D'où : (i) la comparaison réplication vs formule rapide de Hagan (CA ≈ (G'(F)/G(F))·σ²ATM·T, sans smile) isole la **contribution du smile** — à 10Y×30Y, 96 bp contre 70 bp : +26 bp de smile ; (ii) la **troncature du mesh est un choix de modèle**, pas un détail numérique, précisément parce que l'aile basse de Hagan peut être arbitrable (cours du jalon 2, §5.3). Dans le code : `default_mesh`, bornes explicites et documentées.

### 2.4 Validation (comment on sait que c'est juste)

Trois tests de structure : E^A[1] = 1 et E^A[S] = F (exacts par construction — sanity du mesh) ; la réplication d'un payoff (S−K)⁺ redonne le prix Bachelier-SABR direct (cohérence interne) ; et dans le cas dégénéré β=0, ν→0 où le SABR est *exactement* le modèle normal, E^A[S²] = F² + σ²T en fermé — le test quantitatif de la quadrature. C'est le pattern général du repo : chaque brique validée contre un cas où la réponse exacte est connue.

---

## 3. Le spread : le problème de dépendance

### 3.1 Pourquoi c'est un problème nouveau

Le payoff (S30 − S2 − K)⁺ dépend de la **loi jointe** de deux taux. Or les marginales (jalon 2 + §2) épuisent l'information du marché vanille : swaptions 30Y et swaptions 2Y ne disent *rien* sur la co-variation des deux taux. Il faut un input exogène. Le marché le cote comme une **corrélation** — et les spread options *sont* le marché où la corrélation de courbe se traite.

Intuition de sensibilité : Var(S30 − S2) = σ30² + σ2² − 2ρσ30σ2. **Plus ρ est haute, moins le spread bouge**, moins l'option vaut. Vendre un steepener, c'est (pour le client) vendre de la corrélation. Le graphe central de la démo — prix vs ρ, quasi linéaire et fortement décroissant — montre que le prix est *presque une cote de corrélation pure*. C'est LE visuel de ta note technique.

### 3.2 Pricer 1 : le bivarié normal (la cote de desk)

Si chaque taux est gaussien (vol ATM normale), le spread est gaussien, et le caplet sur spread est un prix Bachelier en une ligne avec σ_spread = √(σ30² + σ2² − 2ρσ30σ2). Instantané, transparent, et c'est la référence que tout le monde a en tête. Défaut : ignore le smile — or un steepener strike 0 avec spread forward proche de 0 vit dans la région où le skew des deux taux compte.

### 3.3 Pricer 2 : copule gaussienne, marginales SABR

Le théorème de Sklar : toute loi jointe = marginales + copule. On garde donc les **vraies marginales** (extraites du smile par Breeden-Litzenberger : F_S(x) = 1 + ∂C/∂K, puis recentrées sur le forward CMS-ajusté — approximation de changement de mesure par translation, moment-matching exact sur la loi discrétisée, cf. le commentaire dans `SmileMarginal`) et on n'impose la forme gaussienne **qu'à la dépendance** : (S30, S2) = (q30(Φ(Z1)), q2(Φ(Z2))) avec (Z1, Z2) binormal de corrélation ρ. Prix par quadrature de Gauss-Hermite 2D.

Sur la démo, l'écart copule vs bivarié-normal est de quelques bp — c'est la **valeur du smile dans le produit**, et savoir la décomposer (niveau / skew / ailes) est une discussion de niveau desk.

### 3.4 La critique à connaître (et à formuler soi-même avant qu'on te la fasse)

La copule gaussienne n'a **pas de dépendance de queue** : les co-mouvements extrêmes sont sous-pondérés. Conséquence empirique : un ρ unique ne reprice pas les spread options à tous les strikes — il existe un **smile de corrélation**, exactement l'histoire des tranches de CDO en 2008 (même outil, même défaut). La bonne lecture : ρ est un **paramètre de cotation implicite, par strike** — d'où `implied_correlation()` dans le code, qui inverse le pricer comme on inverse Black-Scholes pour une vol. Les alternatives sérieuses (copule t, modèles de marché du spread, SABR bivarié) sont hors scope mais à citer.

### 3.5 Le coupon complet

Le coupon min(max(L·spread, floor), cap) se décompose en **call spread sur le spread** :

```
coupon = floor + L·[C(floor/L) − C(cap/L)]
```

deux appels au pricer, et la structure apparaît : le client est *long* le caplet de strike floor/L, *short* celui de strike cap/L. Le cap que la banque garde est précisément ce qui rend la note vendable (il finance le levier).

---

## 4. Lecture trading : les risques du steepener (côté desk)

À savoir dérouler si on te demande "et le desk, il porte quoi ?" :

- **Delta de pente** : short le steepening pour le desk qui a vendu la note ; hedge en swaps 30Y vs 2Y (duration-weighted) ou en spread forwards.
- **Convexité/vega CMS** : la jambe CMS 30Y embarque un gros ajustement (51 bp à 5Y !) qui est une position *longue vol et longue ailes* — hedge en swaptions OTM, d'où la réplication comme recette.
- **Corrélation** : non hedgeable proprement (pas de marché liquide profond) → risque de modèle résiduel, géré en réserve/limite. C'est la vraie marge et le vrai risque du produit.
- **Risque de courbe croisé** : le spread forward peut être négatif alors que le spread CMS-ajusté est positif (nos chiffres : −10 bp → +39 bp). Un client qui lit le forward "brut" sous-estime la valeur du produit — et inversement le desk doit expliquer pourquoi le strike ATM-spread n'est pas là où le client le croit. Excellent sujet de conversation client pour un sales.

---

## 5. FAQ d'entretien

**Pourquoi le taux CMS diffère-t-il du forward ?** Parce qu'il est payé sous la mesure Tp-forward alors que le forward est l'espérance sous la mesure annuité ; le ratio des numéraires P(T,Tp)/A(T) est croissant en S, donc la mesure de paiement surpondère les taux hauts : E^{Tp}[S] > F.

**De quoi dépend la taille de l'ajustement ?** De la variance de S (σ²T — il croît avec l'expiry et la vol), de la duration de l'annuité (via G'/G : ~×25 entre un tenor 2Y et 30Y), et du smile (les ailes chargent E[S·G(S)]).

**Pourquoi réplication plutôt que formule fermée ?** La formule rapide linéarise G et ignore le smile ; la réplication est exacte donnée la marginale, utilise tout le smile, et fournit directement le hedge en swaptions. On garde la formule rapide comme contrôle d'ordre de grandeur.

**Pourquoi tronquer l'intégrale de réplication ?** Parce que l'aile basse de Hagan peut impliquer une densité négative (arbitrage) : intégrer jusqu'à la borne du domaine, c'est intégrer l'artefact. La troncature est documentée comme choix de modèle.

**Qu'est-ce qu'une copule et pourquoi la gaussienne est critiquée ?** La copule sépare marginales et dépendance (Sklar). La gaussienne n'a pas de dépendance de queue et impose un ρ unique qui ne tient pas à travers les strikes (smile de corrélation) — même critique que pour les CDO. On la garde comme device de cotation : ρ implicite par strike.

**Ton spread forward est négatif, le produit vaut quand même quelque chose ?** Oui, deux fois : la convexité relève le spread CMS-ajusté (ici de −10 à +39 bp), et l'optionalité valorise la dispersion restante. Le "forward que voit le client" et le "forward que price le desk" ne sont pas le même nombre.

---

## 6. Exercices sur le code

1. **Vérifie le mécanisme du signe** : passe `payment_delay` de 1.0 à 30.0 dans `AnnuityMapping` pour le tenor 30Y (paiement à la fin de la vie du swap). Que devient l'ajustement, et pourquoi ? (Indice : compare la duration du "bond" à celle de l'annuité.)
2. **Décompose la contribution du smile** : reprice `cms_rate` avec un SABR "aplati" (ν=1e-9, ρ=0, α recalé pour garder l'ATM) et compare à la version complète et à la formule de Hagan. Attribue l'écart niveau/skew/ailes.
3. **Trace le smile de corrélation** : calcule `implied_correlation` pour des strikes de −50 à +150 bp à prix générés par une copule t (utilise `scipy.stats.t`) et observe que le ρ gaussien implicite varie par strike.
4. **Sensibilité à la troncature** : fais varier `n_stdev` de 4 à 12 dans `default_mesh` et trace l'ajustement 10Y×30Y. Identifie le plateau — c'est ta zone de confiance numérique — et la zone où l'aile de Hagan pollue.
5. **Question ouverte** : notre recentrage des marginales (translation vers le forward CMS) préserve la variance mais pas les moments supérieurs sous la mesure Tp. Quelle serait l'approche exacte ? (Indice : appliquer le poids G(S) à la densité elle-même.)

---

## Références

- Hagan (2003), *Convexity Conundrums: Pricing CMS Swaps, Caps, and Floors* — le papier fondateur du mapping et de la formule rapide.
- Andersen & Piterbarg, *Interest Rate Modeling*, vol. III, ch. 16 (CMS et TSR models) — le traitement de référence, dont la version normalisée E[SG]/E[G].
- Carr & Madan (1998) — la décomposition en continuum d'options.
- Berrahoui (2004), *Pricing CMS spread options with the smile* — copule + marginales BL, l'approche du module `spread.py`.
