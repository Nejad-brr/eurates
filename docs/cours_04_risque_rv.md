# Cours — Jalon 4 : Risque, boîte à outils RV, et comment raconter le projet

*Dernier jalon. Deux sujets techniques (le risque, le RV souverain) et un sujet tout aussi important : comment ce projet se raconte en entretien.*

---

## 1. Key-rate risk : pourquoi on bumpe les *quotes* et pas les zéros

### 1.1 La définition qui compte

Le risque d'un book se mesure **contre les instruments qu'on peut traiter**. La question du trader n'est pas "que se passe-t-il si le nœud zéro-coupon 10Y bouge ?" (personne ne traite un nœud), mais "que se passe-t-il si le swap 10Y coté bouge de 1 bp ?". D'où la définition implémentée dans `risk/delta.py` : on bumpe **une quote de marché**, on **re-bootstrappe tout le setup multi-courbes**, on reprice. Le vecteur obtenu est directement une recette de hedge : "vendre X de DV01 en 10Y" est actionnable.

Trois subtilités qui font la différence entre une implémentation naïve et une correcte :

- **Le bump se propage à travers le bootstrap.** Avec une interpolation non locale (cubique monotone), bumper la quote 10Y déplace *plusieurs* nœuds — bumper les nœuds directement donnerait un risque faux. C'est le même argument qui imposait le bootstrap global au jalon 1 : les deux choix se répondent.
- **En multi-courbes, un bump OIS a deux effets** : il déplace le discounting de *tous* les produits ET il déplace la courbe Euribor recalibrée (les swaps Euribor repricent avec le nouveau discounting). Le re-bootstrap complet capture ça gratuitement ; une implémentation "une courbe à la fois" le rate.
- **Les checks de cohérence sont non négociables** (et testés) : (i) le key-rate d'un swap 10Y au pair se concentre sur la quote 10Y ; (ii) la somme des key-rates ≈ le DV01 parallèle (écart = convexité croisée, < 2%) ; (iii) le DV01 parallèle d'un swap au pair ≈ son annuité × 1 bp — *sache dériver ce dernier point* : PV = A·(S−K), donc ∂PV/∂S = A au premier ordre.

### 1.2 Bump-and-reprice vs Jacobien

Le bump-and-reprice coûte un re-bootstrap par quote (~30 ici). La route rapide : différentier *à travers* le bootstrap. Le solve global donne le Jacobien J = ∂(par rates)/∂(nœuds) ; par le théorème des fonctions implicites, ∂(nœuds)/∂(quotes) = J⁻¹, et le risque en quotes s'obtient par une multiplication matricielle : risque_quotes = (∂prix/∂nœuds)·J⁻¹. En production on fait ça (ou de l'AAD) ; le bump reste **la référence de validation** — c'est exactement le rôle qu'il a dans le repo, et c'est la bonne réponse à "comment tu validerais une implémentation AAD ?".

### 1.3 Vega buckets

Même logique côté vol : le marché s'organise en nœuds (expiry × tenor), donc le vega se bucketise par nœud. Implémentation : +1 bp sur la vol ATM du nœud, α ré-impliqué à (ρ, ν) fixés — on déplace le **niveau** du smile, pas sa forme — cube reconstruit, reprice. Le test de localité : une swaption ATM 2Y×10Y a >95% de son vega dans son propre bucket. Pour ton steepener : le vega vit dans (5Y, 30Y) et (5Y, 2Y) — dis-le en entretien, c'est la preuve que tu penses en buckets de marché.

---

## 2. La boîte à outils RV souveraine

### 2.1 NSS : un lisseur, pas un modèle d'arbitrage

Nelson-Siegel-Svensson : y(t) = b₀ + b₁·f₁(t/τ₁) + b₂·f₂(t/τ₁) + b₃·f₃(t/τ₂). Lecture des paramètres : **b₀ = niveau long** (y(∞)), **b₀+b₁ = niveau court** (y(0)), **b₂, b₃ = deux bosses** localisées vers τ₁ et τ₂. Deux choses à dire absolument :

- NSS n'est **pas arbitrage-free** — et ce n'est pas son travail. C'est un *lisseur* : la courbe fittée est la juste valeur de référence, et **le résidu de chaque obligation contre elle est le signal cheap/rich**. Le RMSE du fit (0.1 bp sur notre courbe type OAT) dit si la référence est crédible.
- La BCE et la Bundesbank publient leurs courbes *au format NSS* : fitter du NSS sur leurs données est l'exercice canonique, sans aucun problème de licence — c'est la brique "vraies données" naturelle du projet.

Détail d'implémentation défendable : les τᵢ sont reparamétrés en exp() pour rester positifs — même pattern que tanh/exp au jalon 2. La cohérence des patterns à travers le repo est en soi un argument.

### 2.2 PCA : level, slope, curvature — et le fly neutre

Le fait empirique (Litterman-Scheinkman 1991, toujours vrai) : 3 composantes principales des **variations** quotidiennes de courbe expliquent >95% de la variance — niveau (~toutes les loadings de même signe), pente (loadings monotones, un seul changement de signe), courbure (ailes contre ventre). Sur notre historique synthétique 3-facteurs : 81 / 18 / 1 % — et le test vérifie la *structure* (signes, ordre), pas juste les pourcentages.

Deux pièges classiques, tous deux évités et à savoir expliquer :

- **PCA sur les variations, jamais sur les niveaux** : les niveaux sont non stationnaires et leur PCA est dominée par un facteur de tendance parasite.
- **La convention de signe est arbitraire** (un vecteur propre est défini au signe près) : on normalise pour que le facteur niveau charge positivement, sinon les poids de fly changent de signe d'un run à l'autre.

**Le butterfly neutre** : pour (2Y, 5Y, 10Y), poids du ventre fixé à 1, et on résout le système 2×2 qui annule l'exposition à PC1 et PC2. Résultat : (−0.65, +1, −0.35). Ce qui reste dans le P&L du fly : la courbure et le cheap/rich idiosyncratique — le trade de mean-reversion RV classique. C'est la brique qui parle aux *traders* (les jalons 2–3 parlaient aux structureurs/quants) : tu couvres les deux lecteurs de ton CV.

### 2.3 Carry & roll-down : la décomposition exacte

Le carry/roll répond à : *quel est mon P&L si rien ne bouge ?* Achat d'un zéro de maturité m, horizon h, courbe inchangée, financement f. En log-prix :

```
total = y(m)·m − y(m−h)·(m−h) − f·h
      = (y(m) − f)·h            ← carry (portage net du financement)
      + (y(m) − y(m−h))·(m−h)   ← roll-down (glissement le long de la courbe)
```

Vérifie que les deux lignes se somment au total — c'est fait dans la docstring et testé. Sur courbe pentue les deux sont positifs (d'où l'existence des carry trades, structurellement short du risque de repentification : le P&L suppose que la courbe ne bouge pas). Notre démo montre le cas instructif : **le 30Y a un roll-down négatif** (−30 bp p.a.) parce que le long end est inversé — le point 10Y offre 182 bp p.a. total, le 30Y seulement 114. C'est exactement le genre d'asymétrie qu'un monitor de carry sert à repérer — et ça rejoint ton projet carry/roll-down scoped au desk.

---

## 3. La note technique et l'app : les artefacts qui font passer le screening

**La note LaTeX** (`notes/technical_note.pdf`) n'est pas un résumé : c'est la preuve que tu sais écrire un document quantitatif au format recherche — abstract, dérivations, tableaux de résultats chiffrés, limites assumées, références. Le screener qui l'ouvre voit en 30 secondes : multi-courbes, SABR, réplication CMS, copule, tests. Mets le lien GitHub en tête de CV et la note en racine du repo.

**L'app Streamlit** (`app/steepener_app.py`) sert un objectif précis en entretien : montrer que **le produit ne réagit presque pas au shift parallèle mais fortement à la pente et à ρ** — le steepener est un trade de pente/corrélation, pas de duration. Faire constater ça en direct à un trader avec quatre sliders vaut dix minutes d'explication. Architecture à noter : la logique de pricing (`compute_scenario`) est importable et testée sans streamlit — séparation UI/pricing, réflexe d'ingénierie qui se remarque.

**La section Limitations** de la note est stratégique : lister soi-même les simplifications (pas de payment lag, mapping flat-curve, recentrage par translation, troncature de l'aile Hagan, ρ plat) transforme chaque faiblesse en question d'entretien *que tu as préparée*. Un candidat qui connaît les limites de son propre modèle est immédiatement crédible.

---

## 4. Raconter le projet : la narrative en 90 secondes

À réciter (et adapter) :

> « En stage chez Marex j'ai pitché des solutions CMS, dont un steepener 30Y–2Y. J'ai voulu être capable de le pricer moi-même de bout en bout, donc j'ai construit une librairie EUR rates from scratch : bootstrap multi-courbes ESTR/Euribor en moindres carrés global, cube de swaptions en SABR shifté calibré ATM-exact, ajustements de convexité CMS par réplication statique — qui est aussi la recette de hedge en swaptions — et le spread par copule gaussienne avec corrélation implicite. Tout est testé : les instruments de calibration repricent à moins de 0.01 bp et chaque brique est validée contre un cas fermé. Le résultat le plus parlant : sur mon marché de test, le spread forward est à −10 bp mais le spread CMS-ajusté à +39 bp — la convexité retourne le signe de ce que le desk price. Et j'ai une couche risque et un toolkit RV souverain pour la partie trading. »

Les cinq chiffres à avoir en tête : **0.01 bp** (repricing), **51 bp** (CA du CMS 30Y à 5Y), **−10 → +39 bp** (le signe retourné), **26 bp** (la contribution du smile à 10Y×30Y), **(−0.65, 1, −0.35)** (le fly neutre). Un chiffre précis par sujet = crédibilité maximale.

---

## 5. FAQ d'entretien

**Pourquoi bumper les quotes plutôt que les nœuds de courbe ?** Parce que le risque doit être exprimé contre des instruments traitables, et parce qu'avec une interpolation non locale un bump de nœud ne correspond à aucun scénario de marché réalisable. Le bump de quote + re-bootstrap est le scénario "cette quote bouge, tout le reste recalibre".

**Comment accélérer le calcul du risque ?** Jacobien du bootstrap + théorème des fonctions implicites (ou AAD) : le risque devient une multiplication matricielle. Le bump-and-reprice reste la référence de validation.

**Pourquoi PCA sur les variations ?** Les niveaux sont non stationnaires ; leur covariance est dominée par la tendance et les "facteurs" n'ont aucun sens économique.

**Ton fly 2s5s10s est neutre PC1/PC2 — qu'est-ce qui le fait bouger ?** La courbure (PC3), le cheap/rich idiosyncratique du ventre, et le risque de *rotation des loadings* (la structure factorielle elle-même n'est pas constante — la neutralité est conditionnelle à la fenêtre d'estimation).

**Carry positif = trade gagnant ?** Non : le carry est le P&L *conditionnel à une courbe inchangée*. Il rémunère un risque directionnel implicite (repentification, sell-off). Le carry élevé du 10Y dans notre exemple est la contrepartie de sa position sur la courbe, pas de l'argent gratuit.

**Ta note dit que le recentrage des marginales est approximatif — c'est grave ?** C'est une translation qui cale la moyenne CMS exactement mais transporte les moments supérieurs de la mesure annuité. L'exact serait d'appliquer le poids G(S) à la densité elle-même. L'erreur est de second ordre sur un spread proche de la monnaie ; je sais la borner en comparant les deux sur le caplet ATM.

---

## 6. Derniers exercices

1. **Implémente la route Jacobienne** du key-rate risk (ch. 1.2) et valide-la contre `key_rate_dv01` — c'est l'extension la plus valorisable du repo, mentionnée dans la note.
2. **Branche les vraies données** : adaptateur BCE (courbes souveraines NSS publiées) pour la brique RV, et rejoue la démo 04. Zéro problème de licence, et le repo passe de "synthétique" à "données réelles" sur toute la partie souveraine.
3. **Trace le key-rate profile du steepener** (pricer = `compute_scenario` de l'app, bumpé quote par quote) : tu verras la signature "short 2Y / long 30Y" apparaître — l'image parfaite pour la note v2.
4. **Chronomètre** un re-pricing complet du steepener et identifie le goulot (spoiler : les 2×2001 prix Bachelier de `SmileMarginal`). Vectorise `sabr_normal_vol` en NumPy et mesure le gain — histoire de performance concrète à raconter.

---

## Références

- Litterman & Scheinkman (1991), *Common Factors Affecting Bond Returns* — le papier level/slope/curvature.
- Svensson (1994), *Estimating and Interpreting Forward Interest Rates* — l'extension NSS.
- Andersen & Piterbarg, *Interest Rate Modeling*, vol. I (risque de courbe, ch. sur le delta management).
- Documentation BCE : « Euro area yield curves » (méthodologie NSS publiée, source de données idéale).
